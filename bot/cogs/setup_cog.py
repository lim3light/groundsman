from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from owner_control import is_owner_or_admin
import discord
from discord import app_commands
from discord.ext import commands

from utils.logger import get_logger

if TYPE_CHECKING:
    from bot.bot import VerificationBot

log = get_logger(__name__)


######### pagination for config view so it allows to read questions currently set
def _build_config_pages(
    guild: discord.Guild,
    config: "GuildConfig",
) -> list[discord.Embed]:
    """Returns a list of embeds — one per config page."""

    def role_mention(role_id: Optional[str]) -> str:
        if not role_id:
            return "`not set`"
        role = guild.get_role(int(role_id))
        return role.mention if role else f"`{role_id}` *(deleted)*"

    def channel_mention(channel_id: Optional[str]) -> str:
        if not channel_id:
            return "`not set`"
        ch = guild.get_channel(int(channel_id))
        return ch.mention if ch else f"`{channel_id}` *(deleted)*"

    def roles_list(role_ids: list[str]) -> str:
        if not role_ids:
            return "`none`"
        parts = []
        for rid in role_ids:
            role = guild.get_role(int(rid))
            parts.append(role.mention if role else f"`{rid}` *(deleted)*")
        return "\n".join(parts)

    def questions_block(questions: list[str]) -> str:
        if not questions:
            return "`not configured`"
        return "\n".join(f"`{i}.` {q}" for i, q in enumerate(questions, start=1))

    #  Page 1: Server config 
    p1 = discord.Embed(
        title=f"Server Configuration — {guild.name}",
        colour=discord.Colour.blurple(),
        timestamp=config.updated_at,
    )
    p1.add_field(
        name="Verification Roles",
        value=(
            f"Visitor: {role_mention(config.visitor_role_id)}\n"
            f"Fan: {role_mention(config.fan_role_id)}\n"
            f"Rejected: {role_mention(config.rejected_role_id)}"
        ),
        inline=False,
    )
    p1.add_field(
        name="Roles Stripped on Completion",
        value=roles_list(config.roles_to_remove),
        inline=False,
    )
    pena_status = "Enabled" if config.pena_section_enabled else "Disabled"
    p1.add_field(
        name="Peña Invite Verification",
        value=(
            f"Status: **{pena_status}**\n"
            f"Links configured: **{len(config.pena_links)}**\n"
            f"Roles: {roles_list(config.pena_role_ids)}"
        ),
        inline=False,
    )
    ping_mode = "failures, AI low-confidence & severe AI rejections only" if config.mod_ping_failures_only else "all new verifications"
    p1.add_field(
        name=f"Mod Roles (pinged on {ping_mode})",
        value=roles_list(config.mod_role_ids),
        inline=False,
    )
    p1.add_field(
        name="Severe AI Rejection Pings",
        value=", ".join(config.severe_ping_categories) or "`none`",
        inline=False,
    )
    p1.add_field(
        name="Channels",
        value=(
            f"Verification: {channel_mention(config.verification_channel_id)}\n"
            f"Mod Review: {channel_mention(config.mod_review_channel_id)}\n"
            f"Log: {channel_mention(config.log_channel_id)}\n"
            f"Welcome (Fan): {channel_mention(config.welcome_channel_id)}\n"
            f"Welcome (Visitor): {channel_mention(config.welcome_visitor_channel_id)}\n"
            f"Thread for Public Log: {channel_mention(config.public_log_channel_id)}"
        ),
        inline=False,
    )
    auto_status = "Enabled" if config.auto_mode else "Disabled"
    fast_track_status = "Enabled" if config.fast_track_enabled else "Disabled"
    p1.add_field(
        name="Automation",
        value=(
            f"Auto-moderation: **{auto_status}**\n"
            f"Confidence Threshold: **{config.auto_confidence_threshold * 100:.0f}%**\n"
            f"Fast-track: **{fast_track_status}**\n"
            f"OpenRouter Keys: **{len(config.openrouter_keys)}** configured\n"
            f"Text Model: `{config.openrouter_model or 'bot default'}`\n"
            f"Vision Model: `{config.openrouter_vision_model or 'bot default'}`\n"
            f"Backup Model: `{config.openrouter_backup_model or 'bot default'}`"
        ),
        inline=False,
    )
    p1.add_field(
        name="Word Limits",
        value=f"Min: **{config.word_min}** — Max: **{config.word_max}**",
        inline=False,
    )
    p1.add_field(
        name="Account Eligibility",
        value=(
            f"Minimum Account Age: **{config.min_account_age_days} days**"
            if config.min_account_age_days > 0
            else "Minimum Account Age: **Disabled**"
        ),
        inline=False,
    )
    p1.set_footer(text=f"Page 1/3 · Guild ID: {config.guild_id} · Last updated")

    #  Page 2: Questions 
    p2 = discord.Embed(
        title=f"Verification Questions — {guild.name}",
        colour=discord.Colour.blurple(),
        timestamp=config.updated_at,
    )
    p2.add_field(
        name=f"Visitor Questions ({len(config.visitor_questions)})",
        value=questions_block(config.visitor_questions),
        inline=False,
    )
    p2.add_field(
        name=f"Fan Questions ({len(config.fan_questions)})",
        value=questions_block(config.fan_questions),
        inline=False,
    )
    p2.set_footer(text=f"Page 2/3 · Guild ID: {config.guild_id} · Last updated")

    #  Page 3: AI context
    p3 = discord.Embed(
        title=f"AI Reviewer Context — {guild.name}",
        colour=discord.Colour.blurple(),
        timestamp=config.updated_at,
    )
    if config.extra_context:
        preview = config.extra_context[:1000]
        if len(config.extra_context) > 1000:
            preview += "…"
        p3.add_field(
            name=f"Extra Context ({len(config.extra_context)} characters)",
            value=preview,
            inline=False,
        )
    else:
        p3.add_field(name="Extra Context", value="`not set`", inline=False)
    p3.set_footer(text=f"Page 3/3 · Guild ID: {config.guild_id} · Last updated")

    return [p1, p2, p3]


class ConfigPagesView(discord.ui.View):
    """
    Stateless two-button paginator scoped to the invoking user.
    Times out after 5 minutes — ephemeral messages don't need cleanup.
    """

    def __init__(self, pages: list[discord.Embed], author_id: int) -> None:
        super().__init__(timeout=300)
        self._pages = pages
        self._author_id = author_id
        self._current = 0
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.prev_btn.disabled = self._current == 0
        self.next_btn.disabled = self._current == len(self._pages) - 1

    async def _check_author(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self._author_id:
            await interaction.response.send_message(
                "This menu belongs to someone else.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="<< Prev", style=discord.ButtonStyle.danger)
    async def prev_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._check_author(interaction):
            return
        self._current -= 1
        self._update_buttons()
        await interaction.response.edit_message(
            embed=self._pages[self._current], view=self
        )

    @discord.ui.button(label="Next >>", style=discord.ButtonStyle.success)
    async def next_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._check_author(interaction):
            return
        self._current += 1
        self._update_buttons()
        await interaction.response.edit_message(
            embed=self._pages[self._current], view=self
        )

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True  # type: ignore[attr-defined]






class AddContextModal(discord.ui.Modal, title="Server AI Context"):
    context_input = discord.ui.TextInput(
        label="Extra context for the AI reviewer",
        style=discord.TextStyle.paragraph,
        max_length=4000,
        required=False,
        placeholder="e.g. Real Madrid signed <player> in 2026; <player> is now club captain...",
    )

    def __init__(self, guild_config_repo, guild_id: str, current_value: Optional[str]) -> None:
        super().__init__(timeout=600)
        self._guild_config_repo = guild_config_repo
        self._guild_id = guild_id
        if current_value:
            self.context_input.default = current_value

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True, ephemeral=True)
        value = self.context_input.value.strip() or None
        await self._guild_config_repo.set_field(self._guild_id, "extra_context", value)
        if value:
            await interaction.followup.send(f"AI context updated ({len(value)} characters).")
        else:
            await interaction.followup.send("AI context cleared.")
        log.info(
            "configure add_context: guild=%s by=%s chars=%d",
            self._guild_id, interaction.user, len(value or ""),
        )


class SetupCog(commands.Cog, name="Setup"):
    """Admin commands for configuring the verification bot."""

    def __init__(self, bot: VerificationBot) -> None:
        self.bot = bot

    # ── /setup_verification ────────────────────────────────────────────────

    @app_commands.command(
        name="setup_verification",
        description="Post the persistent verification message in this channel.",
    )
    @app_commands.guild_only()
    # @app_commands.default_permissions(administrator=True)
    @is_owner_or_admin()
    async def setup_verification(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)

        guild = interaction.guild
        channel = interaction.channel

        if not isinstance(channel, discord.TextChannel):
            await interaction.followup.send("Run this in a text channel.")
            return

        config = await self.bot.guild_config_repo.get(str(guild.id))

        embed = discord.Embed(
            title="Server Verification",
            description=(
                "Welcome! Please choose your verification path below.\n\n"
                "**👤 Visitor** — new here and want to look around\n"
                "**⭐ Madridista** — you're a fan and want full community access\n"
                + ("**🎟️ Peña Invite** — you're a member of a peña and have its invite link\n"
                   if config.pena_section_enabled else "")
                + "\n"
                "A popup will appear with a few short questions. "
                "Answer honestly and a mod will review your submission shortly. DO NOT use gibberish to bypass word limits.\n"
                "You can answer in English or Spanish."
            ),
            colour=discord.Colour.blurple(),
        )

        min_words = config.word_min
        max_words = config.word_max
        embed.set_footer(text=f"Min {min_words} words, max {max_words} words per answer")

        view = self.bot.make_verification_view(include_pena=config.pena_section_enabled)

        # Re-running in the same channel refreshes the existing message in place
        # (e.g. to show/hide the Peña button) instead of posting a duplicate.
        msg = None
        if config.verification_message_id and config.verification_channel_id == str(channel.id):
            try:
                msg = await channel.fetch_message(int(config.verification_message_id))
                await msg.edit(embed=embed, view=view)
            except discord.NotFound:
                msg = None
        updated_in_place = msg is not None
        if msg is None:
            msg = await channel.send(embed=embed, view=view)

        # Persist message ID and channel ID
        config.verification_channel_id = str(channel.id)
        config.verification_message_id = str(msg.id)
        await self.bot.guild_config_repo.upsert(config)

        await interaction.followup.send(
            f"Verification message {'updated' if updated_in_place else 'posted'} in {channel.mention}. "
            f"Message ID: `{msg.id}`",
            ephemeral=True,
        )
        log.info(
            "Verification message set up: guild=%s channel=%s message=%s",
            guild.id,
            channel.id,
            msg.id,
        )

    # ── /configure ─────────────────────────────────────────────────────────

    configure_group = app_commands.Group(
        name="configure",
        description="Configure bot settings",
        guild_only=True,
        # default_permissions=discord.Permissions(administrator=True),
    )

    @configure_group.command(name="roles", description="Set verification result roles")
    @is_owner_or_admin()
    @app_commands.describe(
        visitor_role="Role given to accepted visitors",
        fan_role="Role given to accepted fans",
        rejected_role="Role given to rejected users",
    )
    async def configure_roles(
        self,
        interaction: discord.Interaction,
        visitor_role: discord.Role,
        fan_role: discord.Role,
        rejected_role: discord.Role,
    ) -> None:
        await interaction.response.defer()
        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.visitor_role_id = str(visitor_role.id)
        config.fan_role_id = str(fan_role.id)
        config.rejected_role_id = str(rejected_role.id)
        await self.bot.guild_config_repo.upsert(config)
        await interaction.followup.send(
            f"Roles configured:\n"
            f"• Visitor: {visitor_role.mention}\n"
            f"• Fan: {fan_role.mention}\n"
            f"• Rejected: {rejected_role.mention}",
        )


    #### remove roles on accept/reject

    @configure_group.command(
    name="remove_roles",
    description="Roles to strip from a user when any verification completes",
    )
    @is_owner_or_admin()
    @app_commands.describe(
        role1="Role to remove on verification completion",
        role2="Second role (optional)",
        role3="Third role (optional)",
        role4="Fourth role (optional)",
        role5="Fifth role (optional)",
    )
    async def configure_remove_roles(
        self,
        interaction: discord.Interaction,
        role1: discord.Role,
        role2: Optional[discord.Role] = None,
        role3: Optional[discord.Role] = None,
        role4: Optional[discord.Role] = None,
        role5: Optional[discord.Role] = None,
    ) -> None:
        await interaction.response.defer()

        roles = [r for r in (role1, role2, role3, role4, role5) if r is not None]
        role_ids = [str(r.id) for r in roles]

        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.roles_to_remove = role_ids
        await self.bot.guild_config_repo.upsert(config)

        role_mentions = " ".join(r.mention for r in roles)
        await interaction.followup.send(
            f"Roles to remove on verification completion set:\n{role_mentions}",
        )
        log.info(
            "remove_roles configured: guild=%s roles=%s",
            interaction.guild.id,
            role_ids,
        )


    #### peña invite verification ####

    @configure_group.command(
        name="pena_section",
        description="Enable or disable the Peña invite verification button",
    )
    @is_owner_or_admin()
    @app_commands.describe(
        enabled="True to allow users to verify via a peña invite link, False to disable it entirely",
    )
    async def configure_pena_section(
        self,
        interaction: discord.Interaction,
        enabled: bool,
    ) -> None:
        await interaction.response.defer()
        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.pena_section_enabled = enabled
        await self.bot.guild_config_repo.upsert(config)

        status = "**ENABLED**" if enabled else "**DISABLED**"
        await interaction.followup.send(
            f"Peña invite verification is now {status}.\n"
            f"Run `/setup_verification` again to {'show' if enabled else 'hide'} the Peña button "
            f"on the verification message."
        )
        log.info("pena_section configured: guild=%s enabled=%s", interaction.guild.id, enabled)

    @configure_group.command(
        name="pena_links",
        description="Set the peña invite links accepted for auto-verification (replaces the full list)",
    )
    @is_owner_or_admin()
    @app_commands.describe(
        links="Comma-separated list of accepted peña invite links",
    )
    async def configure_pena_links(
        self,
        interaction: discord.Interaction,
        links: str,
    ) -> None:
        await interaction.response.defer()

        parsed = [link.strip() for link in links.split(",") if link.strip()]
        deduped = list(dict.fromkeys(parsed))

        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.pena_links = deduped
        await self.bot.guild_config_repo.upsert(config)

        if deduped:
            body = f"Peña links configured ({len(deduped)} total):\n" + "\n".join(f"• {link}" for link in deduped)
        else:
            body = "Peña links cleared."
        await interaction.followup.send(body)
        log.info("pena_links configured: guild=%s count=%d", interaction.guild.id, len(deduped))

    @configure_group.command(
        name="pena_roles",
        description="Roles granted (on top of fan_role) to users verified via a peña invite link",
    )
    @is_owner_or_admin()
    @app_commands.describe(
        role1="Role to grant on peña verification",
        role2="Second role (optional)",
        role3="Third role (optional)",
        role4="Fourth role (optional)",
        role5="Fifth role (optional)",
    )
    async def configure_pena_roles(
        self,
        interaction: discord.Interaction,
        role1: discord.Role,
        role2: Optional[discord.Role] = None,
        role3: Optional[discord.Role] = None,
        role4: Optional[discord.Role] = None,
        role5: Optional[discord.Role] = None,
    ) -> None:
        await interaction.response.defer()

        roles = [r for r in (role1, role2, role3, role4, role5) if r is not None]
        role_ids = [str(r.id) for r in roles]

        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.pena_role_ids = role_ids
        await self.bot.guild_config_repo.upsert(config)

        role_mentions = " ".join(r.mention for r in roles)
        await interaction.followup.send(f"Peña roles set:\n{role_mentions}")
        log.info("pena_roles configured: guild=%s roles=%s", interaction.guild.id, role_ids)


    ################## open router key addition

    @configure_group.command(name="openrouter_keys",
    description="Set up to 5 OpenRouter API keys for this guild (round-robin rotation)",
    )
    @is_owner_or_admin()
    @app_commands.describe(
        key1="Primary OpenRouter API key",
        key2="Second key (optional)",
        key3="Third key (optional)",
        key4="Fourth key (optional)",
        key5="Fifth key (optional)",
    )
    async def configure_openrouter_keys(
        self,
        interaction: discord.Interaction,
        key1: str,
        key2: Optional[str] = None,
        key3: Optional[str] = None,
        key4: Optional[str] = None,
        key5: Optional[str] = None,
    ) -> None:
        await interaction.response.defer()

        keys = [k for k in [key1, key2, key3, key4, key5] if k]

        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.openrouter_keys = keys
        await self.bot.guild_config_repo.upsert(config)

        await interaction.followup.send(
            f"{len(keys)} OpenRouter key(s) saved. Requests will rotate through them.",
        )
        log.info("OpenRouter keys updated: guild=%s count=%d", interaction.guild.id, len(keys))


    ################## AI context addition

    @configure_group.command(
        name="add_context",
        description="Add free-form background info for the AI reviewer (e.g. recent transfers, knowledge-cutoff gaps)",
    )
    @is_owner_or_admin()
    async def add_context(self, interaction: discord.Interaction) -> None:
        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        await interaction.response.send_modal(
            AddContextModal(
                guild_config_repo=self.bot.guild_config_repo,
                guild_id=str(interaction.guild.id),
                current_value=config.extra_context,
            )
        )


    @configure_group.command(
        name="ai_models",
        description="Set custom OpenRouter models for this guild (leave blank to use the bot default)",
    )
    @is_owner_or_admin()
    @app_commands.describe(
        text_model="Model used for text-only analysis (e.g. z-ai/glm-5.3:free)",
        vision_model="Model used when avatar/banner images are analyzed",
        backup_model="Model used when the main one is rate limited or down. Pick one that accepts images",
        reset="If True, clears all overrides and reverts to the bot default models",
    )
    async def configure_ai_models(
        self,
        interaction: discord.Interaction,
        text_model: Optional[str] = None,
        vision_model: Optional[str] = None,
        backup_model: Optional[str] = None,
        reset: bool = False,
    ) -> None:
        await interaction.response.defer()

        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))

        if reset:
            config.openrouter_model = None
            config.openrouter_vision_model = None
            config.openrouter_backup_model = None
        else:
            if text_model:
                config.openrouter_model = text_model
            if vision_model:
                config.openrouter_vision_model = vision_model
            if backup_model:
                config.openrouter_backup_model = backup_model

        await self.bot.guild_config_repo.upsert(config)

        await interaction.followup.send(
            f"Text model: `{config.openrouter_model or 'bot default'}`\n"
            f"Vision model: `{config.openrouter_vision_model or 'bot default'}`\n"
            f"Backup model: `{config.openrouter_backup_model or 'bot default'}`",
        )
        log.info(
            "OpenRouter models updated: guild=%s text=%s vision=%s backup=%s",
            interaction.guild.id, config.openrouter_model, config.openrouter_vision_model,
            config.openrouter_backup_model,
        )


    ########### mod ids to ping
    @configure_group.command(name="ping_mod_roles", description="Roles to ping for verifications, content flags, AI failures and severe AI rejections")
    @app_commands.describe(
        role1="First mod role (optional)",
        role2="Second mod role (optional)",
        role3="Third mod role (optional)",
        role4="Fourth mod role (optional)",
        role5="Fifth mod role (optional)",
        ping_on_failures_only="If True, only ping on filter flags, AI failures/low confidence and severe AI rejections",
        misogyny="Ping mods when the AI rejects for misogyny (omit to leave unchanged)",
        racism="Ping mods when the AI rejects for racism (omit to leave unchanged)",
        violence="Ping mods when the AI rejects for death threats / violence (omit to leave unchanged)",
        other="Ping mods for all other AI rejection reasons (omit to leave unchanged)",
    )
    async def configure_ping_mod_roles(
        self,
        interaction: discord.Interaction,
        role1: Optional[discord.Role] = None,
        role2: Optional[discord.Role] = None,
        role3: Optional[discord.Role] = None,
        role4: Optional[discord.Role] = None,
        role5: Optional[discord.Role] = None,
        ping_on_failures_only: Optional[bool] = None,
        misogyny: Optional[bool] = None,
        racism: Optional[bool] = None,
        violence: Optional[bool] = None,
        other: Optional[bool] = None,
    ) -> None:
        await interaction.response.defer()
        roles = [r for r in (role1, role2, role3, role4, role5) if r is not None]
        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        if roles:
            config.mod_role_ids = [str(r.id) for r in roles]
        if ping_on_failures_only is not None:
            config.mod_ping_failures_only = ping_on_failures_only

        toggles = {"misogyny": misogyny, "racism": racism, "violence": violence, "other": other}
        categories = list(config.severe_ping_categories)
        for name, on in toggles.items():
            if on is True and name not in categories:
                categories.append(name)
            elif on is False and name in categories:
                categories.remove(name)
        config.severe_ping_categories = categories
        await self.bot.guild_config_repo.upsert(config)

        mode_note = (
            "\nPing mode: **failures, AI low-confidence & severe AI rejections only**"
            if config.mod_ping_failures_only
            else "\nPing mode: **all new verifications**"
        )
        severe_note = "\nSevere AI rejection pings: " + (
            ", ".join(f"**{c}**" for c in categories) if categories else "*none*"
        )
        await interaction.followup.send(
            f"Mod roles set: {' '.join(r.mention for r in roles) or '*(unchanged)*'}{mode_note}{severe_note}"
        )

    ### auto mode config command

    @configure_group.command(name="auto_mode", 
        description="llm makes the decision without manual input")
    @is_owner_or_admin()
    @app_commands.describe(
        enabled="True/False",
        confidence_threshold="minimum threshold above which llm can take action in auto mode. default = 80"
    )
    async def configure_auto_moderation(
        self,
        interaction: discord.Interaction,
        enabled: bool,
        confidence_threshold: Optional[int] = 80,
    ) -> None:
        await interaction.response.defer()
 
        if confidence_threshold is not None and not (50 <= confidence_threshold <= 100):
            await interaction.followup.send(
                "Confidence threshold must be between 50 and 100.",
            )
            return
 
        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.auto_mode = enabled
        config.auto_confidence_threshold = (confidence_threshold or 80) / 100.0
        await self.bot.guild_config_repo.upsert(config)
 
        status = "**ENABLED** 🤖" if enabled else "**DISABLED** 🔒"
        await interaction.followup.send(
            f"Auto-moderation {status}\n"
            f"Confidence threshold: **{confidence_threshold}%**\n\n"
            f"{'⚠️ The bot will now accept/reject users automatically when LLM confidence meets the threshold. A log is still posted.' if enabled else 'Mods must review all submissions manually.'}",
        )

        log.info(
            "Auto-moderation updated: guild=%s enabled=%s threshold=%.2f",
            interaction.guild.id,
            enabled,
            config.auto_confidence_threshold,
        )

    @configure_group.command(
        name="fast_track",
        description="Enable or disable returning-user fast-track decisions",
    )
    @is_owner_or_admin()
    @app_commands.describe(
        enabled="True to auto-apply previous decisions, False to force normal review",
    )
    async def configure_fast_track(
        self,
        interaction: discord.Interaction,
        enabled: bool,
    ) -> None:
        await interaction.response.defer()

        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.fast_track_enabled = enabled
        await self.bot.guild_config_repo.upsert(config)

        status = "**ENABLED**" if enabled else "**DISABLED**"
        await interaction.followup.send(
            f"Fast-track verification is now {status}.\n"
            f"{'Returning users with previous decisions will be processed automatically.' if enabled else 'Returning users will go through the normal review thread.'}",
        )

        log.info(
            "Fast-track updated: guild=%s enabled=%s",
            interaction.guild.id,
            enabled,
        )

    @configure_group.command(
        name="min-account-age",
        description="Set the minimum Discord account age required for verification",
    )
    @is_owner_or_admin()
    @app_commands.describe(
        days="Minimum account age in days; use 0 to disable the check",
    )
    async def configure_min_account_age(
        self,
        interaction: discord.Interaction,
        days: int,
    ) -> None:
        await interaction.response.defer()

        if not 0 <= days <= 3650:
            await interaction.followup.send(
                "Minimum account age must be between 0 and 3650 days.",
            )
            return

        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.min_account_age_days = days
        await self.bot.guild_config_repo.upsert(config)

        message = (
            "Minimum account age check is now disabled."
            if days == 0
            else f"Users must now have a Discord account at least **{days} days** old."
        )
        await interaction.followup.send(message)
        log.info(
            "Minimum account age updated: guild=%s days=%s",
            interaction.guild.id,
            days,
        )




    ### channel and other config

    @configure_group.command(name="channels", description="Set mod-review, log, public logs and welcome channels")
    @is_owner_or_admin()
    @app_commands.describe(
        mod_review="Channel where review threads will be created",
        log_channel="Channel for decision logs",
        public_logs_channel="Thread for public logs created under this channel",
        welcome_fan_channel="Channel for welcome messages when a Fan is accepted (omit to leave unchanged)",
        welcome_visitor_channel="Channel for welcome messages when a Visitor is accepted (omit to leave unchanged)",
    )
    async def configure_channels(
        self,
        interaction: discord.Interaction,
        mod_review: discord.TextChannel,
        log_channel: discord.TextChannel,
        public_logs_channel: discord.TextChannel,
        welcome_fan_channel: Optional[discord.TextChannel] = None,
        welcome_visitor_channel: Optional[discord.TextChannel] = None,
    ) -> None:
        await interaction.response.defer()
        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.mod_review_channel_id = str(mod_review.id)
        config.log_channel_id = str(log_channel.id)
        config.public_log_channel_id = str(public_logs_channel.id)
        if welcome_fan_channel is not None:
            config.welcome_channel_id = str(welcome_fan_channel.id)
        if welcome_visitor_channel is not None:
            config.welcome_visitor_channel_id = str(welcome_visitor_channel.id)

        await self.bot.guild_config_repo.upsert(config)

        def _current(channel_id: Optional[str]) -> str:
            if not channel_id:
                return "`not set`"
            ch = interaction.guild.get_channel(int(channel_id))
            return ch.mention if ch else f"`{channel_id}` *(deleted)*"

        await interaction.followup.send(
            f"Channels configured:\n"
            f"• Mod Review: {mod_review.mention}\n"
            f"• Log: {log_channel.mention}\n"
            f"• Welcome (Fan): {_current(config.welcome_channel_id)}\n"
            f"• Welcome (Visitor): {_current(config.welcome_visitor_channel_id)}\n"
            f"• Thread for Public Log: {public_logs_channel.mention}\n"
            f"If a welcome channel isn't set for a role, no welcome message is sent for that role."
        )

    ########### adding questions for visitors and fans ###########
    @configure_group.command(
        name="questions_fans", 
        description="Set verification questions for fans - at least 3") ### description in lookup
    @is_owner_or_admin()
    @app_commands.describe(
        q1="Add your first question",
        q2="Add your second question",
        q3="Add your third question",
        q4="Add your fourth question (optional)",
        q5="Add your fifth question (optional)",
        )
    async def set_fan_questions(
        self,
        interaction: discord.Interaction,
        q1: str,
        q2: str,
        q3: str,
        q4: Optional[str] = None,
        q5: Optional[str] = None,
    ) -> None: ## look up if this is correct

        await interaction.response.defer()

        questions = [q1, q2, q3]

        if q4: 
            questions.append(q4)
        if q5: 
            questions.append(q5)

        # if len(questions) < 3:
        #     await interaction.followup.send(
        #         "At least 3 questions are required.",
        #         ephemeral=True,
        #         )


        config = await self.bot.guild_config_repo.get(
            str(interaction.guild.id))
        
        ### debugging
        # print(questions)
        
        
        config.fan_questions = questions

        # config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        # config.visitor_role_id = str(visitor_role.id)
        # config.fan_role_id = str(fan_role.id)
        # config.rejected_role_id = str(rejected_role.id)

        await self.bot.guild_config_repo.upsert(config)

        await interaction.followup.send(
        "Fan questions updated successfully.",
        )


    @configure_group.command(
        name="visitor_questions", 
        description="Set verification questions for visitors - at least 3") ### description in lookup
    @is_owner_or_admin()
    @app_commands.describe(
        q1="Add your first question",
        q2="Add your second question",
        q3="Add your third question",
        q4="Add your fourth question (optional)",
        q5="Add your fifth question (optional)",
        )
    async def set_visitor_questions(
        self,
        interaction: discord.Interaction,
        q1: str,
        q2: str,
        q3: str,
        q4: Optional[str] = None,
        q5: Optional[str] = None,
    ) -> None: ## look up if this is correct

        await interaction.response.defer()
        questions = [q1, q2, q3]

        if q4: 
            questions.append(q4)
        if q5: 
            questions.append(q5)

        # if len(questions) < 3:
        #     await interaction.followup.send(
        #         "At least 3 questions are required.",
        #         ephemeral=True,
        #         )

        config = await self.bot.guild_config_repo.get(
            str(interaction.guild.id))

        config.visitor_questions = questions

        # config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        # config.visitor_role_id = str(visitor_role.id)
        # config.fan_role_id = str(fan_role.id)
        # config.rejected_role_id = str(rejected_role.id)

        await self.bot.guild_config_repo.upsert(config)

        await interaction.followup.send( ## not response.send_ --- defer'd interaction
        "Visitor questions updated successfully.",
        )



    @configure_group.command(
        name="wordlimits",
        description="Set min/max word count for verification answers",
    )
    @is_owner_or_admin()
    @app_commands.describe(
        minimum="Minimum words per answer (default: 5)",
        maximum="Maximum words per answer (default: 60)",
    )
    async def configure_wordlimits(
        self,
        interaction: discord.Interaction,
        minimum: int,
        maximum: int,
    ) -> None:
        await interaction.response.defer()
        if minimum < 1 or maximum < minimum:
            await interaction.followup.send(
                "Invalid limits: minimum must be >= 1 and maximum must be >= minimum.",
            )
            return
        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.word_min = minimum
        config.word_max = maximum
        await self.bot.guild_config_repo.upsert(config)
        await interaction.followup.send(
            f"Word limits updated: min={minimum}, max={maximum}",
        )

    @configure_group.command(
    name="view",
        description="Display the current configuration for this server",
    )
    @is_owner_or_admin()
    async def configure_view(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()

        guild = interaction.guild
        config = await self.bot.guild_config_repo.get(str(guild.id))

        pages = _build_config_pages(guild, config)
        view = ConfigPagesView(pages=pages, author_id=interaction.user.id)
        await interaction.followup.send(embed=pages[0], view=view)
        log.info("configure view fetched: guild=%s by=%s", guild.id, interaction.user)

    # @configure_group.command(
    # name="view",
    # description="Display the current configuration for this server",
    # )
    # @is_owner_or_admin()
    # async def configure_view(self, interaction: discord.Interaction) -> None:
    #     await interaction.response.defer()
    
    #     guild = interaction.guild
    #     config = await self.bot.guild_config_repo.get(str(guild.id))
    
    #     def role_mention(role_id: Optional[str]) -> str:
    #         if not role_id:
    #             return "`not set`"
    #         role = guild.get_role(int(role_id))
    #         return role.mention if role else f"`{role_id}` *(not found)*"
    
    #     def channel_mention(channel_id: Optional[str]) -> str:
    #         if not channel_id:
    #             return "`not set`"
    #         ch = guild.get_channel(int(channel_id))
    #         return ch.mention if ch else f"`{channel_id}` *(not found)*"
    
    #     def roles_list(role_ids: list[str]) -> str:
    #         if not role_ids:
    #             return "`none`"
    #         parts = []
    #         for rid in role_ids:
    #             role = guild.get_role(int(rid))
    #             parts.append(role.mention if role else f"`{rid}` *(not found)*")
    #         return "\n".join(parts)
    
    #     embed = discord.Embed(
    #         title=f"Server Configuration — {guild.name}",
    #         colour=discord.Colour.blurple(),
    #         timestamp=config.updated_at,
    #     )
    
    #     embed.add_field(
    #         name="Verification Roles",
    #         value=(
    #             f"Visitor: {role_mention(config.visitor_role_id)}\n"
    #             f"Fan: {role_mention(config.fan_role_id)}\n"
    #             f"Rejected: {role_mention(config.rejected_role_id)}"
    #         ),
    #         inline=False,
    #     )
    #     embed.add_field(
    #         name="Roles Stripped on Completion",
    #         value=roles_list(config.roles_to_remove),
    #         inline=False,
    #     )
    #     embed.add_field(
    #         name="Mod Roles (pinged)",
    #         value=roles_list(config.mod_role_ids),
    #         inline=False,
    #     )
    
    #     embed.add_field(
    #         name="Channels",
    #         value=(
    #             f"Verification: {channel_mention(config.verification_channel_id)}\n"
    #             f"Mod Review: {channel_mention(config.mod_review_channel_id)}\n"
    #             f"Log: {channel_mention(config.log_channel_id)}\n"
    #             f"Welcome: {channel_mention(config.welcome_channel_id)}"
    #         ),
    #         inline=False,
    #     )
    
    #     auto_status = "Enabled" if config.auto_mode else "Disabled"
    #     fast_track_status = "Enabled" if config.fast_track_enabled else "Disabled"
    #     embed.add_field(
    #         name="Automation",
    #         value=(
    #             f"Auto-moderation: **{auto_status}**\n"
    #             f"Confidence Threshold: **{config.auto_confidence_threshold * 100:.0f}%**\n"
    #             f"Fast-track: **{fast_track_status}**\n"
    #             f"OpenRouter Keys: **{len(config.openrouter_keys)}** configured"
    #         ),
    #         inline=False,
    #     )
    #     embed.add_field(
    #         name="Word Limits",
    #         value=f"Min: **{config.word_min}** — Max: **{config.word_max}**",
    #         inline=False,
    #     )
    
    #     embed.add_field(
    #         name="Questions Configured",
    #         value=(
    #             f"Visitor: **{len(config.visitor_questions)}** question(s)\n"
    #             f"Fan: **{len(config.fan_questions)}** question(s)"
    #         ),
    #         inline=False,
    #     )
    
    #     embed.set_footer(text=f"Guild ID: {config.guild_id} · Last updated")
    
    #     await interaction.followup.send(embed=embed)
    #     log.info("configure view fetched: guild=%s by=%s", guild.id, interaction.user)
    
    ### setup for cogs
    

async def setup(bot: VerificationBot) -> None:
    await bot.add_cog(SetupCog(bot))
