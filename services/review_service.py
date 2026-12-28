"""
ReviewService — post-submission review pipeline.

Responsibilities:
  - Create private mod-review thread
  - Post LLM analysis embed
  - Finalize a decision (accept/reject):
      role assignment + log + welcome + thread archive
      All side effects run concurrently via asyncio.gather so a
      slow welcome message doesn't block role assignment.
"""

import asyncio
from datetime import datetime
from typing import List, Optional, Set

import discord

from db.guild_config_repo import GuildConfigRepository
from db.models import (
    GuildConfig,
    LLMAnalysis,
    ReviewMethod,
    Verification,
    VerificationStatus,
    VerificationType,
)

from ai.openrouter_client import OpenRouterClient

from db.verification_repo import VerificationRepository
from utils.logger import get_logger
from utils.filter import FilterResult

log = get_logger(__name__)





# ─── Embed builders ──────────────────────────────────────────────────────────

### adding discord.Member to fetch other member details - pfp, status etc
def _submission_embed(verification: Verification, previous_verification: Optional[Verification], member: discord.Member) -> discord.Embed:
    
    ## displaying display avatar as thumbnail of the embed
    

    
    colour = (
        discord.Colour.blue()
        if verification.verification_type == VerificationType.FAN
        else discord.Colour.teal()
    )
    embed = discord.Embed(
        title=f"New {verification.verification_type.value.capitalize()} Verification",
        colour=colour,
        timestamp=verification.created_at,
    )

    embed.set_author(name=verification.username)
    
    if member: 
        embed.set_thumbnail(url=member.display_avatar.url)

   
        embed.add_field(
            name="Account Created",
            value=f"<t:{int(member.created_at.timestamp())}:F>",
            inline=False,
        )



    embed.add_field(name="User ID", value=f"`{verification.user_id}`", inline=True)
    embed.add_field(
        name="Type",
        value=verification.verification_type.value.capitalize(),
        inline=True,
    )
    if verification.clan_tag:
        embed.add_field(name="Server Tag", value=f"`{verification.clan_tag}`", inline=True)
    if verification.banner_url:
        embed.set_image(url=verification.banner_url)

    



    #### setting up the view --- previous records go here
    if previous_verification: 
            
            embed.add_field(
                name="-----------------------------------------",
                value="**Previous Verification**",
                inline=False,
            )

            embed.add_field(
                name="Previous Status",
                value=(
                    f"{previous_verification.verification_type.value.upper()} :: "
                    f"{previous_verification.status.value.upper()} -> "
                    f"{previous_verification.final_role_type.value.upper()}"
                    if previous_verification.final_role_type is not None
                    else
                    f"{previous_verification.verification_type.value.upper()} :: "
                    f"{previous_verification.status.value.upper()}"
                ),
                inline=True,)

            embed.add_field(
                name="Submitted At",
                value=f"<t:{int(previous_verification.created_at.timestamp())}:R>",
                inline=True,
            )
            embed.add_field(
                name="-----------------------------------------",
                value="",
                inline=False,
            )


    for i, qa in enumerate(verification.answers, start=1):


        ### no previous record exists
        embed.add_field(
            name=f"Q{i}: {qa.question}",
            value=f"{qa.answer}\n*({qa.word_count} words)*",
            inline=False,
        )
    embed.set_footer(text="Use the controls below to review this submission.")
    return embed


def _mod_ping(config: GuildConfig) -> str:
    """Returns a mention string for all configured mod roles, or empty string."""
    return " ".join(f"<@&{rid}>" for rid in config.mod_role_ids)


def _severe_category(analysis: LLMAnalysis, config: GuildConfig) -> Optional[str]:
    """Returns the rejection category if it's one this guild pings mods for, else None."""
    if analysis.recommendation != "reject" or analysis.rejection_category is None:
        return None
    category = analysis.rejection_category.value
    return category if category in config.severe_ping_categories else None


def _llm_result_embed(analysis: LLMAnalysis) -> discord.Embed:
    colour = (
        discord.Colour.green()
        if analysis.recommendation == "accept"
        else discord.Colour.red()
    )
    embed = discord.Embed(
        title=f"AI Analysis — {analysis.recommendation.upper()}",
        colour=colour,
    )
    embed.add_field(
        name="Confidence", value=f"{analysis.confidence * 100:.0f}%", inline=True
    )
    if analysis.suggested_role:
        embed.add_field(
            name="Suggested Role",
            value=analysis.suggested_role.capitalize(),
            inline=True,
        )
    if analysis.rejection_category:
        embed.add_field(
            name="Rejection Category",
            value=analysis.rejection_category.value.capitalize(),
            inline=True,
        )
    embed.add_field(
        name="Reasoning", value=analysis.reasoning[:1024], inline=False
    )
    if analysis.red_flags:
        embed.add_field(
            name="⚠️ Red Flags",
            value="\n".join(f"• {f}" for f in analysis.red_flags),
            inline=False,
        )
    embed.set_footer(text="AI recommendation only — a mod must confirm below.")
    return embed


def _log_embed(
    verification: Verification,
    status: VerificationStatus,
    reviewed_by: discord.Member,
    method: ReviewMethod,
) -> discord.Embed:
    accepted = status == VerificationStatus.ACCEPTED
    if accepted:
        colour = (
            discord.Colour.blue()
            if verification.final_role_type == VerificationType.VISITOR
            else discord.Colour.green()
        )
    else:
        colour = discord.Colour.red()
    label = "✅ Accepted" if accepted else "❌ Rejected"

    embed = discord.Embed(
        title=f"Verification {label}",
        colour=colour,
        timestamp=datetime.utcnow(),
    )
    
    embed.add_field(
        name="User",
        value=f"<@{verification.user_id}> (`{verification.username}`)",
        inline=True,
    )
    # embed.add_field(
    #     name="Type",
    #     value=verification.verification_type.value.capitalize(),
    #     inline=True,
    # )

    ### handling conflict 
    embed.add_field(
    name="Applied As",
    value=verification.verification_type.value.capitalize(),
    inline=True,
    )   


    if (
    status == VerificationStatus.ACCEPTED
    and verification.final_role_type
    ):
        embed.add_field(
            name="Granted As",
            value=verification.final_role_type.value.capitalize(),
            inline=True,
        )



    embed.add_field(name="Reviewed By", value=f"<@{reviewed_by.id}>", inline=True)
    embed.add_field(name="Method", value=method.value.upper(), inline=True)

    if verification.llm_analysis:
        ai = verification.llm_analysis
        embed.add_field(
            name="AI Summary",
            value=(
                f"Recommendation: **{ai.recommendation}** "
                f"({ai.confidence * 100:.0f}% confidence)"
                + (f" · Category: **{ai.rejection_category.value}**" if ai.rejection_category else "")
                + f"\n{ai.reasoning[:200]}"
            ),
            inline=False,
        )
    embed.set_footer(text=f"User ID: {verification.user_id}")
    return embed

### feature req --- when a record for user already exists

def _fast_track_embed(
    verification: Verification,
    previous_verification: Verification,
    member: Optional[discord.Member],
) -> discord.Embed:
    role_label = (
        previous_verification.final_role_type.value.capitalize()
        if previous_verification.final_role_type
        else "Unknown"
    )
    embed = discord.Embed(
        title="⚡ Returning User — Fast-Track Applied",
        description=(
            f"Previous record found. Role **{role_label}** assigned automatically.\n"
            f"No manual review required unless you want to override."
        ),
        colour=discord.Colour.yellow(),
        timestamp=datetime.utcnow(),
    )
    if member:
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(
            name="Account Created",
            value=f"<t:{int(member.created_at.timestamp())}:F>",
            inline=False,
        )
    embed.add_field(
        name="User",
        value=f"<@{verification.user_id}> (`{verification.username}`)",
        inline=True,
    )
    embed.add_field(
        name="Applied As (This Time)",
        value=verification.verification_type.value.capitalize(),
        inline=True,
    )
    embed.add_field(
        name="Previous Outcome",
        value=(
            f"{previous_verification.verification_type.value.upper()} → "
            f"{previous_verification.status.value.upper()}"
            + (
                f" → {previous_verification.final_role_type.value.upper()}"
                if previous_verification.final_role_type
                else ""
            )
        ),
        inline=False,
    )
    embed.add_field(
        name="Assigned Role",
        value=f"**{role_label}** (matched from previous record)",
        inline=False,
    )
    embed.add_field(
        name="Previous Submission",
        value=f"<t:{int(previous_verification.created_at.timestamp())}:R>",
        inline=True,
    )
    embed.set_footer(text=f"User ID: {verification.user_id} · Fast-tracked by bot")
    return embed


def _pena_embed(
    verification: Verification,
    member: Optional[discord.Member],
    matched_link: str,
) -> discord.Embed:
    embed = discord.Embed(
        title="🎟️ Peña Invite — Auto-Accepted",
        description="Submitted invite link matched a configured peña. Accepted as Madridista automatically.",
        colour=discord.Colour.yellow(),
        timestamp=datetime.utcnow(),
    )
    if member:
        embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(
        name="User",
        value=f"<@{verification.user_id}> (`{verification.username}`)",
        inline=True,
    )
    embed.add_field(name="Matched Link", value=matched_link, inline=False)
    embed.set_footer(text=f"User ID: {verification.user_id} · Peña-accepted by bot")
    return embed


def _welcome_embed(
    member: discord.Member, verification_type: VerificationType
) -> discord.Embed:
    v_label = "Madridista" if verification_type == VerificationType.FAN else "Visitor"
    embed = discord.Embed(
        title=f"Welcome! 🎉",
        description=(
            f"Please welcome {member.mention} to the server. \n"
            # f"as a verified **{v_label}**!\n\n"
            "Check out the channels and feel free to introduce yourself."
        ),
        colour=discord.Colour.gold(),
        timestamp=datetime.utcnow(),
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    return embed


###### flagging if there are any slurs, links in asnwers


def _flag_log_embed(user: discord.Member, filter_result: FilterResult) -> discord.Embed:
    embed = discord.Embed(
        title="Content Filter — Submission Blocked",
        colour=discord.Colour.orange(),
    )
    embed.add_field(
        name="User",
        value=f"{user.mention} (`{user}` · ID: `{user.id}`)",
        inline=False,
    )
    embed.add_field(
        name="Matched Terms",
        value=", ".join(f"`{t}`" for t in filter_result.matched_terms) or "—",
        inline=False,
    )

####  filtering username and displayinh
    if filter_result.flagged_id:                                    
        embed.add_field(                                            
            name="Flagged Identity (username / nick)",              
            value=", ".join(f"`{s}`" for s in filter_result.flagged_id), 
            inline=False,                                           
        )                                                           


    if filter_result.has_links:
        embed.add_field(name="Links detected", value="Yes", inline=True)
    for i, answer in enumerate(filter_result.flagged_answers, start=1):
        display = answer if len(answer) <= 900 else answer[:900] + "…"
        embed.add_field(name=f"Flagged Answer #{i}", value=display, inline=False)
    embed.set_footer(text="User was shown a generic rejection message — no detail exposed.")
    return embed


def _bulk_review_summary_embed(
    guild: discord.Guild,
    counts: dict[str, int],
    failed: List[str],
    skipped: List[str],
) -> discord.Embed:
    embed = discord.Embed(
        title="🤖 Bulk Review Complete",
        description=f"Ran auto-moderation against all pending verifications in **{guild.name}**.",
        colour=discord.Colour.blurple(),
        timestamp=datetime.utcnow(),
    )
    embed.add_field(name="Processed", value=str(counts["processed"]), inline=True)
    embed.add_field(name="Deferred to manual", value=str(counts["deferred"]), inline=True)
    embed.add_field(name="Failed", value=str(counts["failed"]), inline=True)
    embed.add_field(name="Skipped", value=str(counts["skipped"]), inline=True)
    if failed:
        embed.add_field(
            name="⚠️ Failed user IDs", value=", ".join(f"`{u}`" for u in failed[:20]), inline=False
        )
    if skipped:
        embed.add_field(
            name="Skipped user IDs", value=", ".join(f"`{u}`" for u in skipped[:20]), inline=False
        )
    embed.set_footer(text="Posted independently of the command reply, in case the interaction expired.")
    return embed


def _bypass_notice_embed(member: discord.Member) -> discord.Embed:
    embed = discord.Embed(
        title="Verification — Under Review",
        description=(
            f"{member.mention} your verification was reviewed by the mod team "
            "and is now under review — thank you for your patience!"
        ),
        colour=discord.Colour.blurple(),
        timestamp=datetime.utcnow(),
    )
    return embed





# ─── Service ─────────────────────────────────────────────────────────────────

class ReviewService:
    def __init__(
        self,
        verification_repo: VerificationRepository,
        guild_config_repo: GuildConfigRepository,
        openrouter_client: OpenRouterClient,
    ) -> None:
        self._verifications = verification_repo
        self._configs = guild_config_repo
        self._openrouter = openrouter_client
        # strong references — asyncio only keeps weak ones to running tasks
        self._auto_tasks: Set[asyncio.Task] = set()

    async def current_config(self, guild_id: str) -> GuildConfig:
        """Fresh config, for long-lived callers whose own copy may be outdated."""
        return await self._configs.get(guild_id)

    # ── Thread creation ───────────────────────────────────────────────────
    
    async def create_review_thread(
        self,
        guild: discord.Guild,
        verification: Verification,
        previous_verification: Optional[Verification],
        config: GuildConfig,
        review_view: discord.ui.View,
    ) -> Optional[discord.Thread]:
        if not config.mod_review_channel_id:
            log.error("mod_review_channel_id not configured for guild=%s", guild.id)
            return None

        channel = guild.get_channel(int(config.mod_review_channel_id))
        if not isinstance(channel, discord.TextChannel):
            log.error(
                "mod_review_channel is not a TextChannel: %s",
                config.mod_review_channel_id,
            )
            return None

        thread_name = f"{verification.username[:40]}-{verification.user_id[-4:]}"
        member = guild.get_member(int(verification.user_id))
        if member is None:
            try:
                member = await guild.fetch_member(int(verification.user_id))
            except discord.NotFound:
                log.warning(
                    "Member not found for review thread: user=%s guild=%s",
                    verification.user_id, guild.id,
                )

        # ── Fast-track: returning user with a resolved previous record ────────
        if (
            config.fast_track_enabled
            and previous_verification is not None
            and previous_verification.final_role_type is not None
            and bool(
                config.fan_role_id if previous_verification.final_role_type == VerificationType.FAN
                else config.visitor_role_id if previous_verification.final_role_type == VerificationType.VISITOR
                else config.rejected_role_id
            )
            ):
            log.info(
                "Fast-track triggered: user=%s previous_role=%s",
                verification.user_id,
                previous_verification.final_role_type.value,
            )

            # Determine status from the previous final_role_type.
            # VISITOR and FAN → ACCEPTED; anything else (REJECTED path) → REJECTED.
            fast_status = (
                VerificationStatus.ACCEPTED
                if previous_verification.final_role_type in (
                    VerificationType.FAN, VerificationType.VISITOR
                )
                else VerificationStatus.REJECTED
            )

            try:
                thread = await channel.create_thread(
                    name=f"[FAST] {thread_name}",
                    type=discord.ChannelType.public_thread,
                    auto_archive_duration=10080,
                )
            except discord.HTTPException as exc:
                log.error("Failed to create fast-track thread: %s", exc)
                return None

            await self._verifications.set_thread_id(
                verification.user_id, verification.guild_id, str(thread.id)
            )

            # Resolve in DB before side effects
            bot_member = guild.me
            updated = await self._verifications.resolve(
                thread_id=str(thread.id),
                status=fast_status,
                reviewed_by=str(bot_member.id),
                reviewed_by_username=str(bot_member),
                method=ReviewMethod.FAST_TRACK,          # bot-automated, closest semantic match
                final_role_type=previous_verification.final_role_type,
            )
            if updated:
                verification = updated

            # Post embed + mod ping (no ReviewView controls)
            embed = _fast_track_embed(verification, previous_verification, member)
            await thread.send(embed=embed)
            await thread.send("@here")
            if not config.mod_ping_failures_only:
                ping = _mod_ping(config)
                if ping:
                    await thread.send(
                        f"{ping} — returning user auto-assigned **"
                        f"{previous_verification.final_role_type.value.capitalize()}** "
                        f"based on previous record."
                    )

            # Run role assignment, log, welcome, archive concurrently
            side_effects = [
                self._assign_role(
                    guild, member, fast_status,
                    previous_verification.final_role_type, config
                ),
                self._post_log(
                    guild, verification, fast_status, bot_member,
                    ReviewMethod.FAST_TRACK, config
                ),
                self._post_welcome(
                    guild, member,
                    previous_verification.final_role_type, fast_status, config
                ),
                self._archive_thread(thread),
            ]
            labels = ["role_assign", "log_post", "welcome_post", "thread_archive"]

            if fast_status == VerificationStatus.REJECTED:
                side_effects.append(self._post_rejection_notice(guild, member, config))
                labels.append("rejection_notice")

            results = await asyncio.gather(*side_effects, return_exceptions=True)
            for label, result in zip(labels, results):
                if isinstance(result, Exception):
                    log.error(
                        "fast_track side-effect '%s' failed: %s", label, result
                    )

            log.info(
                "Fast-track complete: user=%s assigned=%s thread=%s",
                verification.user_id,
                previous_verification.final_role_type.value,
                thread.id,
            )
            return thread
        # ── End fast-track ────────────────────────────────────────────────────

        if (
            not config.fast_track_enabled
            and previous_verification is not None
            and previous_verification.final_role_type is not None
        ):
            log.info(
                "Fast-track skipped because it is disabled: user=%s previous_role=%s",
                verification.user_id,
                previous_verification.final_role_type.value,
            )

        # ── Resubmission: post new answers into the existing thread ─────────────
        if (
            previous_verification is not None
            and previous_verification.status == VerificationStatus.RESUBMISSION_REQUESTED
            and previous_verification.thread_id
        ):
            old_thread_id = previous_verification.thread_id
            old_thread = None
            try:
                fetched = await guild.fetch_channel(int(old_thread_id))
                if isinstance(fetched, discord.Thread):
                    old_thread = fetched
            except discord.HTTPException as exc:
                log.warning("Resubmission: could not fetch old thread %s: %s", old_thread_id, exc)

            if old_thread is not None:
                if old_thread.archived or old_thread.locked:
                    try:
                        await old_thread.edit(archived=False, locked=False)
                    except discord.HTTPException as exc:
                        log.error("Resubmission: failed to unarchive thread %s: %s", old_thread_id, exc)

                await self._verifications.set_thread_id(
                    verification.user_id, verification.guild_id, old_thread_id
                )

                separator = discord.Embed(
                    title="🔄 Resubmission Received",
                    description=f"<@{verification.user_id}> has submitted a new application.",
                    colour=discord.Colour.blurple(),
                )
                await old_thread.send(embed=separator)

                embed = _submission_embed(verification, None, member)
                await old_thread.send(embed=embed, view=review_view)

                if not config.mod_ping_failures_only:
                    ping = _mod_ping(config)
                    if ping:
                        await old_thread.send(ping)

                log.info(
                    "Resubmission posted to existing thread: thread=%s user=%s",
                    old_thread_id, verification.user_id,
                )
                return old_thread
            else:
                log.warning(
                    "Resubmission: old thread not found (%s), creating new thread",
                    old_thread_id,
                )
        # ── End resubmission ─────────────────────────────────────────────────────

        # Normal flow continues unchanged from here
        try:
            thread = await channel.create_thread(
                name=thread_name,
                type=discord.ChannelType.public_thread,
                auto_archive_duration=10080,
            )
        except discord.HTTPException as exc:
            log.error("Failed to create review thread: %s", exc)
            return None

        embed = _submission_embed(verification, previous_verification, member)
        mention = member.mention if member else f"<@{verification.user_id}>"
        await thread.send(content=mention, embed=embed, view=review_view)
        await thread.send("@here")
        if not config.mod_ping_failures_only:
            ping = _mod_ping(config)
            if ping:
                await thread.send(ping)

        await self._verifications.set_thread_id(
            verification.user_id, verification.guild_id, str(thread.id)
        )
        log.info(
            "Review thread created: thread=%s user=%s", thread.id, verification.user_id
        )

        if config.auto_mode:
            task = asyncio.create_task(
                self._run_auto_mode(guild, thread, verification, config)
            )
            self._auto_tasks.add(task)
            task.add_done_callback(self._auto_tasks.discard)

        return thread




        # ── LLM result posting ────────────────────────────────────────────────
    async def post_llm_result(
        self,
        thread: discord.Thread,
        analysis: LLMAnalysis,
        confirm_view: discord.ui.View,
    ) -> None:
        embed = _llm_result_embed(analysis)
        await thread.send(embed=embed, view=confirm_view)


    ######################### Auto mode ---- method

    async def _run_auto_mode(
        self,
        guild: discord.Guild,
        thread: discord.Thread,
        verification: Verification,
        config: GuildConfig,
    ) -> None:
        """
        Background entry point for auto-mode. Nothing awaits this task, so any
        unexpected error is logged and surfaced to mods here.
        """
        try:
            # `config` was read when the user opened the form — settings may have changed since
            config = await self.current_config(verification.guild_id)
            if not config.auto_mode:
                log.info("Auto-mode turned off since submission began: thread=%s", thread.id)
                return
            await self._try_auto_finalize(
                guild, thread, verification, config, self._openrouter
            )
        except Exception:
            log.exception("Auto-mode crashed: thread=%s user=%s", thread.id, verification.user_id)
            ping = _mod_ping(config)
            try:
                await thread.send(
                    "⚠️ **Auto-moderation:** hit an unexpected error — please review manually."
                    + (f"\n{ping}" if ping else "")
                )
            except discord.HTTPException as exc:
                log.error("Could not post auto-mode failure notice in thread %s: %s", thread.id, exc)

    async def _try_auto_finalize(
        self,
        guild: discord.Guild,
        thread: discord.Thread,
        verification: Verification,
        config: GuildConfig,
        openrouter_client,  # OpenRouterClient — passed in to avoid circular import issues
    ) -> None:
        """
        Called after thread creation when auto_mode is enabled.
        Runs LLM analysis and finalizes if confidence meets the threshold.
        Falls back silently on any failure — mods can still act manually.
        """
        image_urls = [u for u in [verification.avatar_url, verification.banner_url] if u]
        try:
            analysis = await openrouter_client.analyze_verification(
                verification_type=verification.verification_type,
                answers=verification.answers,
                guild_id=verification.guild_id,
                guild_keys=config.openrouter_keys,
                image_urls=image_urls or None,
                clan_tag=verification.clan_tag,
                model=config.openrouter_model,
                vision_model=config.openrouter_vision_model,
                backup_model=config.openrouter_backup_model,
                extra_context=config.extra_context,
            )
        except RuntimeError as exc:
            log.warning("Auto-mode LLM call failed, falling back to manual: %s", exc)
            ping = _mod_ping(config)
            await thread.send(
                f"⚠️ **Auto-moderation:** AI analysis failed: {exc}\nPlease review manually."
                + (f"\n{ping}" if ping else "")
            )
            return
 
        await self._verifications.set_llm_analysis(str(thread.id), analysis)

        severe = _severe_category(analysis, config)
        severe_alert = f"\n🚨 **Flagged as {severe.upper()}**" if severe else ""

        if analysis.confidence < config.auto_confidence_threshold:
            log.info(
                "Auto-mode: confidence %.2f below threshold %.2f — deferring to mods. thread=%s",
                analysis.confidence,
                config.auto_confidence_threshold,
                thread.id,
            )
            embed = _llm_result_embed(analysis)
            ping = _mod_ping(config)
            await thread.send(
                content=(
                    f"🤖 **Auto-moderation:** Confidence **{analysis.confidence * 100:.0f}%** "
                    f"is below the **{config.auto_confidence_threshold * 100:.0f}%** threshold — "
                    f"manual review required."
                    + severe_alert
                    + (f"\n{ping}" if ping else "")
                ),
                embed=embed,
            )
            return
 
        # Confidence met — act on the LLM recommendation
        status = (
            VerificationStatus.ACCEPTED
            if analysis.recommendation == "accept"
            else VerificationStatus.REJECTED
        )
 
        # For auto-accepts, honour suggested_role if present; else fall back to applied type
        if status == VerificationStatus.ACCEPTED:
            if analysis.suggested_role == "visitor":
                assigned_role_type = VerificationType.VISITOR
            elif analysis.suggested_role == "fan":
                assigned_role_type = VerificationType.FAN
            else:
                assigned_role_type = verification.verification_type
        else:
            assigned_role_type = None
 
        log.info(
            "Auto-mode acting: thread=%s recommendation=%s confidence=%.2f",
            thread.id,
            analysis.recommendation,
            analysis.confidence,
        )
 
        # A mod may have decided while the LLM was running — never override a human.
        current = await self._verifications.get_by_thread(str(thread.id))
        if current is None or current.status != VerificationStatus.PENDING:
            log.info(
                "Auto-mode: thread=%s already %s — skipping auto-finalize",
                thread.id, current.status.value if current else "missing",
            )
            return

        # We need a sentinel Member for reviewed_by — use the bot itself
        bot_member = guild.get_member(guild.me.id)
        if bot_member is None:
            bot_member = guild.me  # always available
 
        await self.finalize(
            guild=guild,
            thread=thread,
            verification=verification,
            status=status,
            reviewed_by=bot_member,
            method=ReviewMethod.LLM,
            config=config,
            assigned_role_type=assigned_role_type,
        )
 
        label = "✅ ACCEPTED" if status == VerificationStatus.ACCEPTED else "❌ REJECTED"
        ping = _mod_ping(config) if severe else ""
        await thread.send(
            f"🤖 **Auto-moderation:** {label} "
            f"(confidence: {analysis.confidence * 100:.0f}%)\n"
            f"*Reasoning: {analysis.reasoning[:300]}*"
            + severe_alert
            + (f"\n{ping}" if ping else "")
        )


    ##### Bulk review ---- runs the auto-moderation engine against every PENDING record

    async def review_all_pending(
        self, guild: discord.Guild, config: GuildConfig
    ) -> dict[str, int]:
        """
        Run _try_auto_finalize against every currently-PENDING verification in
        the guild, regardless of config.auto_mode (only create_review_thread's
        caller gates on that flag — this method doesn't).
        """
        records = await self._verifications.get_pending_by_guild(str(guild.id))

        counts = {"processed": 0, "deferred": 0, "failed": 0, "skipped": 0}
        failed_users: List[str] = []
        skipped_users: List[str] = []

        for verification in records:
            try:
                if not verification.thread_id:
                    log.warning(
                        "review_all_pending: no thread_id, skipping. user=%s guild=%s",
                        verification.user_id, guild.id,
                    )
                    counts["skipped"] += 1
                    skipped_users.append(verification.user_id)
                    continue

                try:
                    thread = await guild.fetch_channel(int(verification.thread_id))
                except discord.HTTPException as exc:
                    log.warning(
                        "review_all_pending: could not fetch thread %s: %s",
                        verification.thread_id, exc,
                    )
                    counts["skipped"] += 1
                    skipped_users.append(verification.user_id)
                    continue

                if not isinstance(thread, discord.Thread):
                    log.warning(
                        "review_all_pending: channel %s is not a thread, skipping.",
                        verification.thread_id,
                    )
                    counts["skipped"] += 1
                    skipped_users.append(verification.user_id)
                    continue

                await self._try_auto_finalize(
                    guild, thread, verification, config, self._openrouter
                )

                updated = await self._verifications.get_by_thread(str(thread.id))
                if updated is not None and updated.status == VerificationStatus.PENDING:
                    counts["deferred"] += 1
                else:
                    counts["processed"] += 1

            except Exception as exc:
                log.error(
                    "review_all_pending: failed on user=%s thread=%s: %s",
                    verification.user_id, verification.thread_id, exc,
                )
                counts["failed"] += 1
                failed_users.append(verification.user_id)

        log.info(
            "review_all_pending complete: guild=%s counts=%s", guild.id, counts,
        )

        # Posted independently of the command's interaction followup — bulk runs can
        # take a while, and a slow/large batch risks the 15-minute webhook token expiry.
        if config.log_channel_id:
            channel = guild.get_channel(int(config.log_channel_id))
            if isinstance(channel, discord.TextChannel):
                await channel.send(
                    embed=_bulk_review_summary_embed(guild, counts, failed_users, skipped_users)
                )

        return counts

    ### FLAG
    async def post_flag_log(
        self,
        guild: discord.Guild,
        user: discord.Member,
        filter_result: FilterResult,
        config: GuildConfig,
        view: Optional[discord.ui.View] = None,
    ) -> None:
        if not config.log_channel_id:
            return
        channel = guild.get_channel(int(config.log_channel_id))
        if not isinstance(channel, discord.TextChannel):
            return
        await channel.send(content="@here", embed=_flag_log_embed(user, filter_result), view=view)

        ping = _mod_ping(config)
        if ping:
            await channel.send(ping)

    async def post_bypass_notice(
        self,
        guild: discord.Guild,
        member: discord.Member,
        config: GuildConfig,
    ) -> None:
        if not config.public_log_channel_id:
            return
        channel = guild.get_channel(int(config.public_log_channel_id))
        if not isinstance(channel, discord.TextChannel):
            return
        await channel.send(embed=_bypass_notice_embed(member))
        log.info("Bypass notice sent: user=%s guild=%s", member.id, guild.id)


    
    ################## resubmission request services
    async def request_resubmission(
            self,
        guild: discord.Guild,
        thread: discord.Thread,
        verification: Verification,
        mod: discord.Member,
        reason: str,
        config: GuildConfig,
        resubmit_view: Optional[discord.ui.View] = None,
    ) -> bool:
        updated = await self._verifications.request_resubmission(
            thread_id=str(thread.id),
            mod_id=str(mod.id),
            mod_username=str(mod),
            reason=reason,
        )
        if updated is None:
            log.warning(
                "request_resubmission: no eligible (pending/rejected) record for thread=%s",
                thread.id,
            )
            return False
        member: Optional[discord.Member] = guild.get_member(int(verification.user_id))
        if member is None:
            try:
                member = await guild.fetch_member(int(verification.user_id))
            except discord.NotFound:
                member = None
        # Rejected threads are archived+locked — unlock so the bot can post,
        # then re-archive at the end regardless of starting state.
        if thread.archived or thread.locked:
            try:
                await thread.edit(archived=False, locked=False)
            except discord.HTTPException as exc:
                log.error("Failed to unlock thread %s for resubmission: %s", thread.id, exc)
        try:
            await thread.send(f"🔄 **Resubmission requested** by {mod.mention}:\n{reason}")
        except discord.HTTPException as exc:
            log.error("Failed to post resubmission note in thread %s: %s", thread.id, exc)
        results = await asyncio.gather(
            self._post_resubmission_notice(guild, member, verification, reason, config, resubmit_view),
            self._archive_thread(thread),
            return_exceptions=True,
        )
        for label, result in zip(["resubmit_notice", "thread_archive"], results):
            if isinstance(result, Exception):
                log.error("request_resubmission side-effect '%s' failed: %s", label, result)
        log.info(
            "Resubmission request complete: user=%s thread=%s by=%s",
            verification.user_id, thread.id, mod,
        )
        return True

    async def _post_resubmission_notice(
        self,
        guild: discord.Guild,
        member: Optional[discord.Member],
        verification: Verification,
        reason: str,
        config: GuildConfig,
        resubmit_view: Optional[discord.ui.View] = None,
    ) -> None:
        if member is None or not config.public_log_channel_id:
            return
        channel = guild.get_channel(int(config.public_log_channel_id))
        if not isinstance(channel, discord.TextChannel):
            return

        embed = discord.Embed(
            title="Verification — Changes Requested",
            description=(
                "Mods have reviewed your application and need some changes before it can be approved.\n\n"
                f"**What to address:**\n{reason}\n\n"
                + ("Click the button below to resubmit. If the button doesn't work, please go to verification channel again." if resubmit_view else "Please click the verify button again when you're ready to resubmit.")
            ),
            colour=discord.Colour.yellow(),
            timestamp=datetime.utcnow(),
        )
        embed.set_footer(text="Your previous submission has been closed.")

        await channel.send(content=member.mention, embed=embed, view=resubmit_view)
        log.info("Resubmission notice sent: user=%s guild=%s", member.id, guild.id)


    












    # ── Finalization ──────────────────────────────────────────────────────

    async def finalize(
        self,
        guild: discord.Guild,
        thread: discord.Thread,
        verification: Verification,
        status: VerificationStatus,
        reviewed_by: discord.Member,
        method: ReviewMethod,
        config: GuildConfig,
        assigned_role_type: Optional[VerificationType] = None,
        extra_role_ids: Optional[List[str]] = None,
    ) -> None:
        """
        Apply a decision. Side effects run concurrently — a failure in one
        (e.g. welcome message) does not block the others.

        extra_role_ids are granted on top of the normal outcome role when
        status is ACCEPTED (e.g. a peña role stacked on top of fan_role) —
        purely additive, never stripped by the outcome-role override logic.
        """

        effective_role_type = (   #### fix for log embed, granted as won't show assigned role type as default in case of rejection now 
            (assigned_role_type or verification.verification_type)
            if status == VerificationStatus.ACCEPTED
            else VerificationType.REJECTED
        )


        # 1. Resolve in DB first
        updated = await self._verifications.resolve(
            thread_id=str(thread.id),
            status=status,
            reviewed_by=str(reviewed_by.id),
            reviewed_by_username=str(reviewed_by),
            method=method,
            final_role_type=effective_role_type,
        )



        if updated:
            verification = updated  # use DB-confirmed version

        


        # 2. Fetch member (may have left the server)
        member: Optional[discord.Member] = guild.get_member(int(verification.user_id))
        if member is None:
            try:
                member = await guild.fetch_member(int(verification.user_id))
            except discord.HTTPException:
                log.warning(
                    "Member %s not found — likely left the server.", verification.user_id
                )

        # 3. Run all side effects concurrently
        side_effects = [
            self._assign_role(guild, member, status, effective_role_type, config, extra_role_ids),
            self._post_log(guild, verification, status, reviewed_by, method, config),
            self._post_welcome(guild, member, effective_role_type, status, config),
            self._archive_thread(thread),
        ]
        labels = ["role_assign", "log_post", "welcome_post", "thread_archive"]

        if status == VerificationStatus.REJECTED:
            side_effects.append(self._post_rejection_notice(guild, member, config))
            labels.append("rejection_notice")

        results = await asyncio.gather(*side_effects, return_exceptions=True)

        for label, result in zip(labels, results):
            if isinstance(result, Exception):
                log.error("finalize() side-effect '%s' failed: %s", label, result)


        log.info(
            "Verification finalized: user=%s status=%s method=%s by=%s",
            verification.user_id,
            status.value,
            method.value,
            reviewed_by,
        )

    # ── Peña invite auto-accept ────────────────────────────────────────────

    async def finalize_pena(
        self,
        guild: discord.Guild,
        verification: Verification,
        config: GuildConfig,
        matched_link: str,
    ) -> Optional[discord.Thread]:
        """
        Auto-accept a peña-invite verification: creates an audit thread,
        then runs it through the same finalize() path as any other decision
        (fan_role + config.pena_role_ids stacked on top via extra_role_ids).
        """
        if not config.mod_review_channel_id:
            log.error("mod_review_channel_id not configured for guild=%s", guild.id)
            return None

        channel = guild.get_channel(int(config.mod_review_channel_id))
        if not isinstance(channel, discord.TextChannel):
            log.error("mod_review_channel is not a TextChannel: %s", config.mod_review_channel_id)
            return None

        thread_name = f"[PEÑA] {verification.username[:40]}-{verification.user_id[-4:]}"
        try:
            thread = await channel.create_thread(
                name=thread_name,
                type=discord.ChannelType.public_thread,
                auto_archive_duration=10080,
            )
        except discord.HTTPException as exc:
            log.error("Failed to create peña verification thread: %s", exc)
            return None

        await self._verifications.set_thread_id(
            verification.user_id, verification.guild_id, str(thread.id)
        )

        member = guild.get_member(int(verification.user_id))
        if member is None:
            try:
                member = await guild.fetch_member(int(verification.user_id))
            except discord.NotFound:
                member = None

        await thread.send(embed=_pena_embed(verification, member, matched_link))

        await self.finalize(
            guild=guild,
            thread=thread,
            verification=verification,
            status=VerificationStatus.ACCEPTED,
            reviewed_by=guild.me,
            method=ReviewMethod.PENA,
            config=config,
            assigned_role_type=VerificationType.FAN,
            extra_role_ids=config.pena_role_ids,
        )

        log.info(
            "Peña verification finalized: user=%s thread=%s link=%s",
            verification.user_id, thread.id, matched_link,
        )
        return thread

    async def revoke_pena_roles(
        self,
        guild: discord.Guild,
        member: discord.Member,
        config: GuildConfig,
    ) -> List[discord.Role]:
        """Strips configured pena_role_ids from a member. Returns the roles removed."""
        if not config.pena_role_ids:
            return []
        roles = [
            r for rid in config.pena_role_ids
            if (r := guild.get_role(int(rid))) is not None and r in member.roles
        ]
        if roles:
            await member.remove_roles(*roles, reason="Peña verification revoked")
            log.info(
                "Revoked %d peña role(s) from member %s: %s",
                len(roles), member.id, [r.name for r in roles],
            )
        return roles

    # ── Side effect helpers ───────────────────────────────────────────────

    async def _assign_role(
        self,
        guild: discord.Guild,
        member: Optional[discord.Member],
        status: VerificationStatus,
        verification_type: Optional[VerificationType],
        config: GuildConfig,
        extra_role_ids: Optional[List[str]] = None,
    ) -> None:
        if member is None:
            return

        role_id: Optional[str] = (
            (config.fan_role_id if verification_type == VerificationType.FAN else config.visitor_role_id)
            if status == VerificationStatus.ACCEPTED
            else config.rejected_role_id
        )

        # Strip configured holding roles (e.g. "Unverified")
        if config.roles_to_remove:
            roles_to_strip = [
                r for rid in config.roles_to_remove
                if (r := guild.get_role(int(rid))) is not None
                and r in member.roles
            ]
            if roles_to_strip:
                await member.remove_roles(
                    *roles_to_strip,
                    reason=f"Verification completed ({status.value}) — holding roles stripped",
                )
                log.info(
                    "Stripped %d holding role(s) from member %s: %s",
                    len(roles_to_strip), member.id, [r.name for r in roles_to_strip],
                )

        #  strip stale outcome roles (visitor/fan/rejected) — independent of roles_to_remove
        outcome_role_ids = {config.visitor_role_id, config.fan_role_id, config.rejected_role_id}
        outcome_role_ids.discard(role_id)  # never strip the role we're about to grant
        stale_roles = [
            r for rid in outcome_role_ids
            if rid and (r := guild.get_role(int(rid))) is not None and r in member.roles
        ]
        if stale_roles:
            await member.remove_roles(
                *stale_roles,
                reason=f"Verification override → {status.value}",
            )
            log.info(
                "Stripped %d stale outcome role(s) from member %s: %s",
                len(stale_roles), member.id, [r.name for r in stale_roles],
            )

        if not role_id:
            log.warning(
                "No role configured for status=%s type=%s",
                status.value,
                verification_type.value if verification_type else "none",
            )
        else:
            role = guild.get_role(int(role_id))
            if role is None:
                log.error("Role %s not found in guild %s", role_id, guild.id)
            else:
                await member.add_roles(role, reason=f"Verification {status.value}")
                log.info("Role '%s' assigned to member %s", role.name, member.id)

        if status == VerificationStatus.ACCEPTED and extra_role_ids:
            extra_roles = [
                r for rid in extra_role_ids
                if (r := guild.get_role(int(rid))) is not None and r not in member.roles
            ]
            if extra_roles:
                await member.add_roles(*extra_roles, reason=f"Verification {status.value} (extra roles)")
                log.info(
                    "Granted %d extra role(s) to member %s: %s",
                    len(extra_roles), member.id, [r.name for r in extra_roles],
                )

    async def _post_log(
        self,
        guild: discord.Guild,
        verification: Verification,
        status: VerificationStatus,
        reviewed_by: discord.Member,
        method: ReviewMethod,
        config: GuildConfig,
    ) -> None:
        if not config.log_channel_id:
            return
        channel = guild.get_channel(int(config.log_channel_id))
        if not isinstance(channel, discord.TextChannel):
            return
        await channel.send(embed=_log_embed(verification, status, reviewed_by, method))

    async def _post_welcome(
        self,
        guild: discord.Guild,
        member: Optional[discord.Member],
        verification_type: VerificationType,
        status: VerificationStatus,
        config: GuildConfig,
    ) -> None:
        if status != VerificationStatus.ACCEPTED or member is None:
            return
        channel_id = (
            config.welcome_channel_id if verification_type == VerificationType.FAN
            else config.welcome_visitor_channel_id if verification_type == VerificationType.VISITOR
            else None
        )
        if not channel_id:
            return
        channel = guild.get_channel(int(channel_id))
        if not isinstance(channel, discord.TextChannel):
            return
        await channel.send(content=member.mention, embed=_welcome_embed(member, verification_type))

    async def _archive_thread(self, thread: discord.Thread) -> None:
        await thread.edit(archived=True, locked=True)



    ##### FOR CHANNEL CHANEELELEL
    
    async def _post_rejection_notice(
        self,
        guild: discord.Guild,
        member: Optional[discord.Member],
        config: GuildConfig,
            ) -> None:
        """Ping rejected user in verification channel."""
        if member is None or not config.public_log_channel_id:
            return
        channel = guild.get_channel(int(config.public_log_channel_id))
        if not isinstance(channel, discord.TextChannel):
            return

        embed = discord.Embed(
            title=f"Verification Update:",
            description=(
                f"Your verification was reviewed and was not approved. You still have access to visitor section.\n\n"
            ),
            colour=discord.Colour.red(),
        )

        # view = discord.ui.View(timeout=None)
        # if config.verification_message_id:
        #     jump_url = (
        #         f"https://discord.com/channels/{guild.id}"
        #         f"/{config.verification_channel_id}"
        #         f"/{config.verification_message_id}"
        #     )
            # view.add_item(discord.ui.Button(
            #     label="Reapply",
            #     url=jump_url,
            #     style=discord.ButtonStyle.link,
            #     emoji="🔄",
            # ))

        await channel.send(
            content=member.mention,
            embed=embed,
            # view=view if view.children else None,
        )
        log.info("Rejection notice sent: user=%s guild=%s", member.id, guild.id)


    # """for public logs in thread"""

    # async def _get_or_create_public_log_thread(
    #     self,
    #     guild: discord.Guild,
    #     config: GuildConfig,
    # ) -> Optional[discord.Thread]:
    #     channel = guild.get_channel(int(config.public_log_channel_id))
    #     if not isinstance(channel, discord.TextChannel):
    #         return None

    #     if config.public_log_channel_id:
    #         try:
    #             thread = await guild.fetch_channel(int(config.public_log_channel_id))
    #             if isinstance(thread, discord.Thread):
    #                 if thread.archived:
    #                     await thread.edit(archived=False)
    #                 return thread
    #         except discord.HTTPException:
    #             pass  # thread deleted or inaccessible — fall through to create

    #     try:
    #         thread = await channel.create_thread(
    #             name="📋 Public Verification Logs",
    #             type=discord.ChannelType.public_thread,
    #             auto_archive_duration=10080,
    #         )
    #         await self._configs.set_field(
    #             config.guild_id, "public_log_thread_id", str(thread.id)
    #         )
    #         log.info("Public log thread created: %s guild=%s", thread.id, guild.id)
    #         return thread
    #     except discord.HTTPException as exc:
    #         log.error("Failed to create public log thread: %s", exc)
    #         return None

    # async def _post_rejection_notice(
    #     self,
    #     guild: discord.Guild,
    #     member: Optional[discord.Member],
    #     config: GuildConfig,
    # ) -> None:
    #     if member is None or not config.public_log_channel_id:
    #         return

    #     thread = await self._get_or_create_public_log_thread(guild, config)
    #     if thread is None:
    #         return

    #     embed = discord.Embed(
    #         title="Verification Not Approved",
    #         description=(
    #             "Your verification was reviewed and was not approved. "
    #             "You still have access to the visitor section."
    #         ),
    #         colour=discord.Colour.red(),
    #     )
    #     await thread.send(content=member.mention, embed=embed)
    #     log.info("Rejection notice sent: user=%s guild=%s", member.id, guild.id)
