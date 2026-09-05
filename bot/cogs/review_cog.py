from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Dict, Optional, List, Tuple

from bot.bot import VerificationBot


from bot.cogs.setup_cog import SetupCog
import discord
from discord import app_commands
from discord.ext import commands
from utils.logger import get_logger


from db.models import (
    GuildConfig,
    ReviewMethod,
    Verification,
    VerificationStatus,
    VerificationType,
)
 
from datetime import datetime
from bot.cogs.setup_cog import ConfigPagesView  # pagination from setup


if TYPE_CHECKING:
    from bot.bot import VerificationBot



#  cog setup + group - verify: group registers correctly
#  shared lookup helper (_get_thread_context) - verify: returns verification + config or errors cleanly
#  /review accept_visitor - verify: calls finalize() with VISITOR role type
#  /review accept_fan    - verify: calls finalize() with FAN role type
#  /review reject        - verify: calls finalize() with REJECTED status
#  ghuard: already resolved verifications --->>> verify - idempotency check


log = get_logger(__name__)

RECLOSE_DELAY_SECONDS = 600
_TERMINAL_STATUSES = (
    VerificationStatus.ACCEPTED,
    VerificationStatus.REJECTED,
    VerificationStatus.EXPIRED,
)



###################### fetch record verification view 
def _verification_embed(v: Verification, idx: int, total: int) -> discord.Embed:
    status_colour = {
        VerificationStatus.ACCEPTED: discord.Colour.green(),
        VerificationStatus.REJECTED: discord.Colour.red(),
        VerificationStatus.PENDING:  discord.Colour.gold(),
        VerificationStatus.EXPIRED:  discord.Colour.dark_grey(),
        VerificationStatus.RESUBMISSION_REQUESTED: discord.Colour.yellow(),
    }.get(v.status, discord.Colour.blurple())

    embed = discord.Embed(
        title=f"Verification Record {idx}/{total}",
        colour=status_colour,
        timestamp=v.created_at,
    )
    embed.add_field(name="User", value=f"<@{v.user_id}> (`{v.username}`)", inline=False)
    embed.add_field(name="Applied As", value=v.verification_type.value.capitalize(), inline=True)
    embed.add_field(name="Status", value=v.status.value.upper(), inline=True)
    embed.add_field(
        name="Final Role",
        value=v.final_role_type.value.capitalize() if v.final_role_type else "—",
        inline=True,
    )
    embed.add_field(
        name="Reviewed By",
        value=(f"{v.reviewed_by_username} (`{v.reviewed_by}`)" if v.reviewed_by else "—"),
        inline=True,
    )
    embed.add_field(
        name="Method",
        value=v.review_method.value.upper() if v.review_method else "—",
        inline=True,
    )
    embed.add_field(
        name="Thread",
        value=f"<#{v.thread_id}>" if v.thread_id else "—",
        inline=True,
    )

    if v.llm_analysis:
        ai = v.llm_analysis
        embed.add_field(
            name="AI Analysis",
            value=(
                f"**{ai.recommendation}** ({ai.confidence * 100:.0f}%)\n"
                f"{ai.reasoning[:300]}"
            ),
            inline=False,
        )

    # Answers — truncate to respect the 1024-char field cap
    for i, qa in enumerate(v.answers, start=1):
        val = f"{qa.answer}\n*({qa.word_count} words)*"
        embed.add_field(name=f"Q{i}: {qa.question[:240]}", value=val[:1024], inline=False)

    embed.set_footer(text=f"Record {idx}/{total} · Created")
    return embed


def _pending_embed(
    records: List[Verification], idx: int, total_pages: int, total_count: int
) -> discord.Embed:
    embed = discord.Embed(
        title=f"Pending Verifications ({total_count})",
        colour=discord.Colour.gold(),
    )
    for v in records:
        thread_ref = f"<#{v.thread_id}>" if v.thread_id else "no thread"
        embed.add_field(
            name=f"{v.verification_type.value.capitalize()} — {v.username}",
            value=(
                f"<@{v.user_id}> · {thread_ref}\n"
                f"Submitted <t:{int(v.created_at.timestamp())}:R>"
            ),
            inline=False,
        )
    embed.set_footer(text=f"Page {idx}/{total_pages}")
    return embed


####################################################################################################3


class ReviewCog(commands.Cog, name="Review"):

    # 
    # Manager commands for manually triggernig review of user verification process 
    # (fallback in case bot goes down)
    # view buttons are in memory and need bot running with registered view
    # ReviewView is not a persistent view:: 
    #  created per thread with specific verification data injected via submit
    # 


    def __init__(self, bot:VerificationBot) -> None:
        self.bot = bot
        # keyed by guild_id — also doubles as the strong reference asyncio.create_task
        # needs so the task can't be silently GC'd mid-run, and as the re-entrancy guard
        self._bulk_review_tasks: Dict[int, asyncio.Task] = {}
        self._slow_mode_tasks: Dict[int, asyncio.Task] = {}
        # keyed by thread_id — debounces repeated pokes at a resolved thread into
        # a single re-archive timer instead of stacking one per message/update
        self._reclose_tasks: Dict[int, asyncio.Task] = {}

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        thread = message.channel
        if not isinstance(thread, discord.Thread):
            return

        existing = self._reclose_tasks.get(thread.id)
        if existing is not None and not existing.done():
            return

        verification = await self.bot.verification_repo.get_by_thread(str(thread.id))
        if verification is None or verification.status not in _TERMINAL_STATUSES:
            return

        async def _reclose() -> None:
            try:
                await asyncio.sleep(RECLOSE_DELAY_SECONDS)
                await thread.edit(archived=True, locked=True)
                log.info(
                    "Re-archived resolved thread after activity: thread=%s status=%s",
                    thread.id, verification.status.value,
                )
            except discord.HTTPException as exc:
                log.warning("Failed to re-archive thread %s: %s", thread.id, exc)
            finally:
                self._reclose_tasks.pop(thread.id, None)

        self._reclose_tasks[thread.id] = asyncio.create_task(_reclose())

    # print("AFTER INTIT")

    ## thread details for pending verification using get_by_thread from verification_repo

    async def _get_thread_context(self, interaction):

        # print("inside getthreadcontext")
        thread = interaction.channel
        # print("this is thread ---", thread, thread.id)
        if not isinstance(thread, discord.Thread):
            await interaction.followup.send("Must be run inside a review thread.")
            return None

        verification = await self.bot.verification_repo.get_by_thread(str(thread.id))

        if verification is None:
            # print("inside NONE")
            await interaction.followup.send("No verification record found for this thread.")
            return None


        # ####### PENDING BLOCKK -- preventing rewrite

        # if verification.status != VerificationStatus.PENDING:
        #     # print("INSIDE NOT PENDINg")
        #     await interaction.followup.send(
        #         f"Already **{verification.status.value.upper()}** — no action needed.")
        #     return None


        # print("VEVRIFICATION", verification)
        config = await self.bot.guild_config_repo.get(verification.guild_id)
        return verification, config



    ### accept commands, making category 

    review_group = app_commands.Group(
        name = "review",
        description = "Review commands for verification (can override decisions)",
        default_permissions=discord.Permissions(ban_members=True),
    )


    @review_group.command(
        name="accept_visitor",
        description="Accept this user as a Visitor",)
    # @app_commands.describe(
    #     visitor_role="Role given to accepted visitors",
    #     fan_role="Role given to accepted fans",
    #     rejected_role="Role given to rejected users",
    # )
    async def accept_visitor(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)
 
        ctx = await self._get_thread_context(interaction)
        if ctx is None:
            return
        # print("inside accept visitor")
        verification, config = ctx
        mod = interaction.user
 
        await self.bot.review_service.finalize(
            guild=interaction.guild,
            thread=interaction.channel,
            verification=verification,
            status=VerificationStatus.ACCEPTED,
            reviewed_by=mod,
            method=ReviewMethod.MANUAL,
            config=config,
            assigned_role_type=VerificationType.VISITOR,
        )
 
        await interaction.followup.send(
            f"**Accepted as Visitor** — processed by {mod.mention}",
        )
        log.info(
            "review accept_visitor: thread=%s user=%s by=%s",
            interaction.channel.id,
            verification.user_id,
            mod,
        )


    @review_group.command(name="accept_fan", description="accept user in thread as a fan")
    # @app_commands.describe(
    # )
    async def accept_fan(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)
 
        ctx = await self._get_thread_context(interaction)
        if ctx is None:
            return
        # print("inside accept fan")
        verification, config = ctx
        mod = interaction.user
 
        await self.bot.review_service.finalize(
            guild=interaction.guild,
            thread=interaction.channel,
            verification=verification,
            status=VerificationStatus.ACCEPTED,
            reviewed_by=mod,
            method=ReviewMethod.MANUAL,
            config=config,
            assigned_role_type=VerificationType.FAN,
        )
 
        await interaction.followup.send(
            f"**Accepted as Madridista** — processed by {mod.mention}",
        )
        log.info(
            "review accept_fan: thread=%s user=%s by=%s",
            interaction.channel.id,
            verification.user_id,
            mod,
        )

    @review_group.command(
        name="reject",
        description="Reject this verification",
    )
    async def reject(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)

        ctx = await self._get_thread_context(interaction)
        if ctx is None:
            return
        # print("inside reject visitor")
        verification, config = ctx
        mod = interaction.user
 
        await self.bot.review_service.finalize(
            guild=interaction.guild,
            thread=interaction.channel,
            verification=verification,
            status=VerificationStatus.REJECTED,
            reviewed_by=mod,
            method=ReviewMethod.MANUAL,
            config=config,
            assigned_role_type=VerificationType.REJECTED, ## switched
        )
 
        await interaction.followup.send(
            f"**Rejected** — processed by {mod.mention}",
        )
        log.info(
            "review reject: thread=%s user=%s by=%s",
            interaction.channel.id,
            verification.user_id,
            mod,
        )


    @review_group.command(
        name="revoke_pena",
        description="Revoke peña-granted roles from a user",
    )
    @app_commands.describe(
        user_id="User ID to revoke peña roles from (optional if run inside their verification thread)",
    )
    async def revoke_pena(
        self,
        interaction: discord.Interaction,
        user_id: Optional[str] = None,
    ) -> None:
        await interaction.response.defer(thinking=True)

        guild = interaction.guild
        mod = interaction.user

        target_user_id = user_id
        if target_user_id is None:
            thread = interaction.channel
            if not isinstance(thread, discord.Thread):
                await interaction.followup.send(
                    "Provide a `user_id`, or run this inside the user's verification thread."
                )
                return
            verification = await self.bot.verification_repo.get_by_thread(str(thread.id))
            if verification is None:
                await interaction.followup.send("No verification record found for this thread.")
                return
            target_user_id = verification.user_id

        config = await self.bot.guild_config_repo.get(str(guild.id))
        if not config.pena_role_ids:
            await interaction.followup.send("No peña roles are configured for this server.")
            return

        member = guild.get_member(int(target_user_id))
        if member is None:
            try:
                member = await guild.fetch_member(int(target_user_id))
            except discord.NotFound:
                member = None
        if member is None:
            await interaction.followup.send(f"User `{target_user_id}` is not in this server.")
            return

        removed = await self.bot.review_service.revoke_pena_roles(guild, member, config)
        if not removed:
            await interaction.followup.send(f"{member.mention} has no peña roles to revoke.")
            return

        await interaction.followup.send(
            f"**Revoked peña role(s)** from {member.mention}: "
            f"{' '.join(r.mention for r in removed)} — processed by {mod.mention}"
        )
        log.info(
            "review revoke_pena: user=%s guild=%s roles=%s by=%s",
            target_user_id, guild.id, [r.id for r in removed], mod,
        )


    @review_group.command(
    name="lookup",
    description="Fetch all verification records for a user from the database",
    )
    @app_commands.describe(
        user_id="Discord user ID to look up",
        guild_id="Guild ID (optional — defaults to this server)",
    )
    async def lookup(
        self,
        interaction: discord.Interaction,
        user_id: str,
        guild_id: Optional[str] = None,
    ) -> None:
        await interaction.response.defer(thinking=True)

        target_guild = guild_id or str(interaction.guild_id)

        records = await self.bot.verification_repo.get_all_for_user(user_id, target_guild)
        if not records:
            await interaction.followup.send(
                f"No verification records found for user `{user_id}` in guild `{target_guild}`.",
            )
            return

        pages = [
            _verification_embed(v, idx, len(records))
            for idx, v in enumerate(records, start=1)
        ]

        view = ConfigPagesView(pages=pages, author_id=interaction.user.id)
        await interaction.followup.send(embed=pages[0], view=view)
        log.info(
            "review lookup: user=%s guild=%s records=%d by=%s",
            user_id, target_guild, len(records), interaction.user,
        )



    @review_group.command(
        name="pending",
        description="List all pending verification threads in this server",
    )
    async def pending(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)

        records = await self.bot.verification_repo.get_pending_by_guild(
            str(interaction.guild_id)
        )
        if not records:
            await interaction.followup.send("No pending verifications.")
            return

        page_size = 10
        chunks = [records[i:i + page_size] for i in range(0, len(records), page_size)]
        pages = [
            _pending_embed(chunk, idx, len(chunks), len(records))
            for idx, chunk in enumerate(chunks, start=1)
        ]

        if len(pages) == 1:
            await interaction.followup.send(embed=pages[0])
        else:
            view = ConfigPagesView(pages=pages, author_id=interaction.user.id)
            await interaction.followup.send(embed=pages[0], view=view)

        log.info(
            "review pending: guild=%s count=%d by=%s",
            interaction.guild_id, len(records), interaction.user,
        )


    @review_group.command(
        name="review_all",
        description="Run AI auto-moderation against every currently-pending verification in this server",
    )
    async def review_all(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)

        guild_id = interaction.guild_id
        existing = self._bulk_review_tasks.get(guild_id)
        if existing is not None and not existing.done():
            await interaction.followup.send(
                "A bulk review is already running for this server — wait for it to finish."
            )
            return

        config = await self.bot.guild_config_repo.get(str(guild_id))
        records = await self.bot.verification_repo.get_pending_by_guild(str(guild_id))
        if not records:
            await interaction.followup.send("No pending verifications.")
            return

        guild = interaction.guild
        mod = interaction.user

        async def _run() -> None:
            try:
                await self.bot.review_service.review_all_pending(guild, config)
            except Exception:
                log.exception("review_all: background run failed for guild=%s", guild_id)
            finally:
                self._bulk_review_tasks.pop(guild_id, None)

        self._bulk_review_tasks[guild_id] = asyncio.create_task(_run())

        await interaction.followup.send(
            f"Started bulk review of **{len(records)}** pending verification(s) — "
            f"a summary with counts will be posted to the log channel when it's done."
        )
        log.info(
            "review review_all: started background run guild=%s by=%s count=%d",
            guild_id, mod, len(records),
        )


    @review_group.command(
        name="slow_mode",
        description="Temporarily disable AI auto-moderation, then auto-review the backlog once it ends",
    )
    @app_commands.describe(minutes="How long to disable auto-moderation for (1-1440 minutes)")
    async def slow_mode(
        self, interaction: discord.Interaction, minutes: app_commands.Range[int, 1, 1440]
    ) -> None:
        await interaction.response.defer(thinking=True)

        guild_id = interaction.guild_id
        existing = self._slow_mode_tasks.get(guild_id)
        if existing is not None and not existing.done():
            await interaction.followup.send("Slow mode is already active for this server.")
            return

        config = await self.bot.guild_config_repo.get(str(guild_id))
        if not config.auto_mode:
            await interaction.followup.send(
                "Auto-moderation is already disabled for this server — nothing to slow down."
            )
            return

        config.auto_mode = False
        await self.bot.guild_config_repo.upsert(config)

        guild = interaction.guild
        mod = interaction.user

        async def _run() -> None:
            try:
                await asyncio.sleep(minutes * 60)
                # Re-fetch rather than reuse the captured config — a mod may have
                # changed other fields (threshold, roles, etc.) during the window.
                fresh_config = await self.bot.guild_config_repo.get(str(guild_id))
                fresh_config.auto_mode = True
                await self.bot.guild_config_repo.upsert(fresh_config)
                await self.bot.review_service.review_all_pending(guild, fresh_config)
            except Exception:
                log.exception("slow_mode: background run failed for guild=%s", guild_id)
            finally:
                self._slow_mode_tasks.pop(guild_id, None)

        self._slow_mode_tasks[guild_id] = asyncio.create_task(_run())

        await interaction.followup.send(
            f"**Slow mode enabled** for **{minutes} minute(s)** — AI auto-moderation is now "
            f"disabled. New and existing pending verifications will just wait for manual review "
            f"until it ends, then auto-moderation resumes and the backlog is reviewed automatically "
            f"(summary posted to the log channel)."
        )
        log.info(
            "review slow_mode: guild=%s by=%s minutes=%d", guild_id, mod, minutes,
        )


    ##### Adding resubmit slahs comand here

    @review_group.command(
        name="resubmit",
        description="Request user to resubmit with reason (only PENDING/REJECTED)",
    )
    @app_commands.describe(reason="What the user should address in their resubmission")
    async def resubmit(self, interaction: discord.Interaction, reason: str) -> None:
        await interaction.response.defer(thinking=True)

        ctx = await self._get_thread_context(interaction)
        if ctx is None:
            return

        verification, config = ctx

        from bot.views.resubmit_view import ResubmitView
        resubmit_view = ResubmitView(
            member_id=int(verification.user_id),
            verification_type=verification.verification_type,
            config=config,
            verification_service=self.bot.verification_service,
            review_service=self.bot.review_service,
            verification_repo=self.bot.verification_repo,
            openrouter_client=self.bot.openrouter_client,
        )

        success = await self.bot.review_service.request_resubmission(
            guild=interaction.guild,
            thread=interaction.channel,
            verification=verification,
            mod=interaction.user,
            reason=reason,
            config=config,
            resubmit_view=resubmit_view,
        )

        if not success:
            await interaction.followup.send(
                "This verification has already been resolved — no action taken."
            )
            return

        await interaction.followup.send(
            f"Resubmission requested — {interaction.user.mention} notified."
        )
        log.info(
            "review resubmit: thread=%s user=%s by=%s",
            interaction.channel.id, verification.user_id, interaction.user,
        )



### setup for bot - registered in main
async def setup(bot: VerificationBot) -> None:
    await bot.add_cog(ReviewCog(bot))

