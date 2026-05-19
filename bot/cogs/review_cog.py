from __future__ import annotations

from typing import TYPE_CHECKING, Optional, List, Tuple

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
 
if TYPE_CHECKING:
    from bot.bot import VerificationBot



#  cog setup + group - verify: group registers correctly
#  shared lookup helper (_get_thread_context) - verify: returns verification + config or errors cleanly
#  /review accept_visitor - verify: calls finalize() with VISITOR role type
#  /review accept_fan    - verify: calls finalize() with FAN role type
#  /review reject        - verify: calls finalize() with REJECTED status
#  ghuard: already resolved verifications --->>> verify - idempotency check


log = get_logger(__name__)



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

    print("AFTER INTIT")

    ## thread details for pending verification using get_by_thread from verification_repo

    async def _get_thread_context(self, interaction):

        print("inside getthreadcontext")
        thread = interaction.channel
        print("this is thread ---", thread, thread.id)
        if not isinstance(thread, discord.Thread):
            await interaction.followup.send("Must be run inside a review thread.", ephemeral=True)
            return None

        verification = await self.bot.verification_repo.get_by_thread(str(thread.id))

        if verification is None:
            print("inside NONE")
            await interaction.followup.send("No verification record found for this thread.", ephemeral=True)
            return None

        if verification.status != VerificationStatus.PENDING:
            print("INSIDE NOT PENDINg")
            await interaction.followup.send(
                f"Already **{verification.status.value.upper()}** — no action needed.",
                ephemeral=True,
            )
            return None
        print("VEVRIFICATION", verification)
        config = await self.bot.guild_config_repo.get(verification.guild_id)
        return verification, config



    ### accept commands, making category 

    review_group = app_commands.Group(
        name = "review",
        description = "Review commands for verificatoin",
        default_permissions=discord.Permissions(manage_roles=True),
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
        print("inside accept visitor")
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
        print("inside accept fan")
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
            f"**Accepted as RM Fan** — processed by {mod.mention}",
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
        print("inside reject visitor")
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
            assigned_role_type=None,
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



### setup for bot - registered in main
async def setup(bot: VerificationBot) -> None:
    await bot.add_cog(ReviewCog(bot))

