import logging
import os
import asyncio
import re
from datetime import datetime, time, timezone

import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

import mod_alerts
from solidarity_tech import check_membership
from database import add_member, deactivate_member, get_member, get_member_by_email, init_db
from email_verification import generate_and_send, has_pending, pending_email, verify_code
from sync import run_sync

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger(__name__)

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = int(os.getenv("DISCORD_GUILD_ID"))
MEMBER_ROLE_NAME = "DSA Member"
LAPSED_ROLE_NAME = "Lapsed Member"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# mod channel for verification posts, blank = off
MOD_LOG_CHANNEL_ID = os.getenv("MOD_LOG_CHANNEL_ID", "").strip()
# successful verifications, e.g. #user-updates, blank = off
SUCCESS_CHANNEL_ID = os.getenv("SUCCESS_CHANNEL_ID", "").strip()
# DM new people how to verify
WELCOME_DM = os.getenv("WELCOME_DM", "0").strip() == "1"
VERIFICATION_CHANNEL_ID = os.getenv("VERIFICATION_CHANNEL_ID", "").strip()

bad_codes = mod_alerts.BadCodeCounter(alert_at=3)

intents = discord.Intents.default()
intents.members = True
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)


async def tell_mods(text: str):
    await mod_alerts.post(client, MOD_LOG_CHANNEL_ID, text)


def get_member_role(guild: discord.Guild) -> discord.Role | None:
    return discord.utils.get(guild.roles, name=MEMBER_ROLE_NAME)


def get_lapsed_role(guild: discord.Guild) -> discord.Role | None:
    return discord.utils.get(guild.roles, name=LAPSED_ROLE_NAME)


@client.event
async def on_ready():
    init_db()
    await tree.sync(guild=discord.Object(id=GUILD_ID))
    weekly_sync.start()
    log.info(f"Logged in as {client.user} — ready.")


@client.event
async def on_member_join(member: discord.Member):
    if not WELCOME_DM or member.bot or member.guild.id != GUILD_ID:
        return
    where = f"<#{VERIFICATION_CHANNEL_ID}>" if VERIFICATION_CHANNEL_ID else "the #verification channel"
    try:
        await member.send(
            "Welcome to the Boston DSA Discord! To get into the member channels, "
            f"go to {where} and type `/verify` with the email you used to join DSA. "
            "We'll email you a 6-digit code, and you enter it with `/confirm`."
        )
    except discord.HTTPException:
        pass  # DMs off


@tree.command(
    name="verify",
    description="Verify your DSA membership to receive the DSA Member role.",
    guild=discord.Object(id=GUILD_ID),
)
@app_commands.describe(email="The email address associated with your DSA membership")
async def verify(interaction: discord.Interaction, email: str):
    await interaction.response.defer(ephemeral=True)
    discord_id = str(interaction.user.id)
    email = email.strip().lower()

    if not EMAIL_RE.match(email):
        await interaction.followup.send(
            "That doesn't look like a valid email address. Please try again.",
            ephemeral=True,
        )
        return

    existing = get_member(discord_id)
    if existing and existing["is_active"]:
        await interaction.followup.send(
            "You're already verified as a DSA member!", ephemeral=True
        )
        return

    existing_by_email = get_member_by_email(email)
    if existing_by_email and existing_by_email["discord_id"] != discord_id:
        await interaction.followup.send(
            "That email is already linked to another Discord account. "
            "If you think this is a mistake, please reach out to an organizer.",
            ephemeral=True,
        )
        await tell_mods(
            f"⚠️ {mod_alerts.who(interaction.user)} tried to verify with `{email}`, "
            f"but that email is already linked to <@{existing_by_email['discord_id']}>. "
            "Could be a second account or a typo. `/unlink` the old one if it's the same person."
        )
        return

    if has_pending(discord_id):
        await interaction.followup.send(
            "A verification code was already sent to your email. "
            "Use `/confirm` to enter it, or wait 10 minutes to request a new one.",
            ephemeral=True,
        )
        return

    try:
        await asyncio.to_thread(generate_and_send, discord_id, email)
    except Exception as e:
        log.error(f"Failed to send verification email to discord_id={discord_id}: {type(e).__name__}")
        await interaction.followup.send(
            "Failed to send the verification email. Please try again or contact an organizer.",
            ephemeral=True,
        )
        await tell_mods(
            f"⚠️ Couldn't send the verification email to {mod_alerts.who(interaction.user)} (`{email}`): "
            f"{type(e).__name__}. They were told to try again. If this keeps happening, the bot's email "
            "settings need a look."
        )
        return

    await interaction.followup.send(
        f"A 6-digit verification code has been sent to **{email}**.\n"
        "Use `/confirm` with that code to complete verification. It expires in 10 minutes.",
        ephemeral=True,
    )


@tree.command(
    name="confirm",
    description="Enter the verification code sent to your email.",
    guild=discord.Object(id=GUILD_ID),
)
@app_commands.describe(code="The 6-digit code from your verification email")
async def confirm(interaction: discord.Interaction, code: str):
    await interaction.response.defer(ephemeral=True)
    discord_id = str(interaction.user.id)

    sent_to = pending_email(discord_id)
    valid, email = verify_code(discord_id, code)
    if not valid:
        await interaction.followup.send(
            "That code is invalid or has expired. Use `/verify` to request a new one.",
            ephemeral=True,
        )
        if bad_codes.failed(discord_id):
            detail = f"the code went to `{sent_to}`" if sent_to else "they may not have run `/verify` first"
            await tell_mods(
                f"⚠️ {mod_alerts.who(interaction.user)} has entered a wrong or expired code "
                f"{bad_codes.alert_at} times ({detail}). They might not be getting the email."
            )
        return
    bad_codes.reset(discord_id)

    try:
        is_member = await asyncio.to_thread(check_membership, email)
    except Exception as e:
        log.error(f"Solidarity Tech API error for discord_id={discord_id}: {type(e).__name__}")
        await interaction.followup.send(
            "Could not check your membership status right now. Please try again later.",
            ephemeral=True,
        )
        await tell_mods(
            f"⚠️ Couldn't reach Solidarity Tech to check {mod_alerts.who(interaction.user)} (`{email}`). "
            "They were told to try again later. Check them by hand if they ask."
        )
        return

    if not is_member:
        await interaction.followup.send(
            "Your email was verified, but your DSA membership doesn't appear to be active. "
            "If you think this is a mistake, please reach out to an organizer.",
            ephemeral=True,
        )
        await tell_mods(
            f"⚠️ {mod_alerts.who(interaction.user)} confirmed `{email}`, but it isn't an active member "
            "in Solidarity Tech. They may be new, in their grace period, or using a different email. "
            "Please check by hand and reach out."
        )
        return

    guild = client.get_guild(GUILD_ID)
    role = get_member_role(guild)
    lapsed_role = get_lapsed_role(guild)
    guild_member = guild.get_member(interaction.user.id)

    if guild_member:
        roles_to_add = [r for r in [role] if r]
        roles_to_remove = [r for r in [lapsed_role] if r and r in guild_member.roles]
        if roles_to_add:
            await guild_member.add_roles(*roles_to_add, reason="Verified DSA member via /verify")
        if roles_to_remove:
            await guild_member.remove_roles(*roles_to_remove, reason="Membership re-verified")

    add_member(discord_id, email)

    await interaction.followup.send(
        "Verified! You've been given the **DSA Member** role. Welcome, comrade!",
        ephemeral=True,
    )
    await mod_alerts.post(client, SUCCESS_CHANNEL_ID, f"✅ {mod_alerts.who(interaction.user)} verified and got the DSA Member role.")


@tree.command(
    name="lookup",
    description="Look up the DSA email address linked to a Discord member. (Mods only)",
    guild=discord.Object(id=GUILD_ID),
)
@app_commands.describe(member="The Discord member to look up")
@app_commands.checks.has_role("Moderator")
async def lookup(interaction: discord.Interaction, member: discord.Member):
    row = get_member(str(member.id))
    if not row:
        await interaction.response.send_message(
            f"{member.display_name} has no verified membership on record.",
            ephemeral=True,
        )
        return

    status = "active" if row["is_active"] else "inactive (membership lapsed)"
    await interaction.response.send_message(
        f"**{member.display_name}** — `{row['email']}` ({status})",
        ephemeral=True,
    )


@tree.command(
    name="unlink",
    description="Unlink a Discord member's DSA membership record so they can re-verify. (Mods only)",
    guild=discord.Object(id=GUILD_ID),
)
@app_commands.describe(member="The Discord member to unlink")
@app_commands.checks.has_role("Moderator")
async def unlink(interaction: discord.Interaction, member: discord.Member):
    row = get_member(str(member.id))
    if not row or not row["is_active"]:
        await interaction.response.send_message(
            f"{member.display_name} has no active membership record to unlink.",
            ephemeral=True,
        )
        return

    role = get_member_role(interaction.guild)
    if role and role in member.roles:
        await member.remove_roles(role, reason=f"Membership unlinked by moderator {interaction.user}")

    deactivate_member(str(member.id))

    try:
        await member.send(
            "Your DSA membership verification in the Boston DSA Discord has been unlinked by a moderator. "
            "You can re-verify at any time using `/verify`."
        )
    except discord.Forbidden:
        pass  # User has DMs disabled — not a blocker

    await interaction.response.send_message(
        f"Unlinked **{member.display_name}**. They can now re-verify with a new account.",
        ephemeral=True,
    )


@unlink.error
async def unlink_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingRole):
        await interaction.response.send_message(
            "You don't have permission to use this command.", ephemeral=True
        )


@lookup.error
async def lookup_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingRole):
        await interaction.response.send_message(
            "You don't have permission to use this command.", ephemeral=True
        )


@tasks.loop(time=time(12, 0, tzinfo=timezone.utc))
async def weekly_sync():
    # Runs daily at noon UTC and does the check on Saturdays (gives National's Friday data update time to propagate)
    if datetime.now(timezone.utc).weekday() != 5:  # 5 = Saturday
        return
    guild = client.get_guild(GUILD_ID)
    role = get_member_role(guild)
    lapsed_role = get_lapsed_role(guild)
    if guild and role:
        await run_sync(guild, role, lapsed_role)
    else:
        log.warning("Weekly sync skipped — could not find guild or DSA Member role.")


@weekly_sync.before_loop
async def before_weekly_sync():
    await client.wait_until_ready()


client.run(DISCORD_TOKEN)
