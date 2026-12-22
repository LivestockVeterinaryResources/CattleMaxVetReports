---
name: get-started
description: Walks a brand-new user through everything before their first herd - Git, downloading (cloning) the repository, and putting their CattleMax exports in data/ - then hands over to setup-herd. Use when someone says they are new, "get me started", "help me get set up", "how do I install this", "how do I get the repo", "how do I export from CattleMax", or when Claude is opened in a folder that is not yet a clone of this repository. For setting up a herd whose data is already in data/, use setup-herd instead.
---

# Get a new user started

The person may never have used Git, GitHub or a terminal. Plain words, one step at
a time: say what the step is for, do it (or tell them exactly what to click), check
it worked, then move on. **One question at a time.** Users are producers, staff and
vets alike, so don't assume clinical training.

## Ground rules

- **They type their own passwords and codes.** Never enter a password, one-time
  code or token for them, and never create an account for them.
- **Ask once before installing** anything, listing what and why.
- **Never commit or push herd data.**

## Step 0 - Where are they?

Check, without asking:
- `git --version` (is Git installed?)
- whether the current folder is a clone of this repository
  (`git remote get-url origin` ends in `CattleMaxVetReports.git`)
- if it is, whether `data/` holds any export folders

Skip every step that is already done, and tell them in one line what you found.

## Step 1 - Git

Git downloads the repository and keeps it up to date. Claude Code on Windows
usually installs it already. If `git --version` fails, ask once, then:

```powershell
winget install --id Git.Git -e
```

A new terminal (or restarting Claude Code) may be needed before `git` is found.

## Step 2 - Download the repository

The repository is public, so **no GitHub account is needed**. Ask where they keep
projects; suggest `C:\GIT`. Then, from that folder:

```powershell
git clone https://github.com/LivestockVeterinaryResources/CattleMaxVetReports.git
```

To get updates later: `git pull` in the repository folder.

## Step 3 - Open it in Claude Code

They should start a new Claude Code session in the folder they just downloaded, so
the project's own instructions and skills load. In the desktop app, that means
choosing the folder when starting a session. Tell them to type `/get-started` in
that session to carry on with step 4.

## Step 4 - Put the herd data in `data\`

1. **The export.** Show them `reference/cattlemax_export_steps.png` (an annotated
   CattleMax screen with no herd's details on it) and these steps:
   - They need **administrator** access to the herd's CattleMax account.
   - Click the **gear** icon at the top left (1).
   - Scroll down to **Account Data Export** (2).
   - Click **Create Account Data Export** (3).

   CattleMax **emails them** a download link, usually within a few minutes. Wait
   for them to say it has arrived. If what they see differs from the picture,
   point them to CattleMax's own help. Don't guess at CattleMax's menus.
2. **Into `data\`.** They click the link in the email to download the zip (usually
   to Downloads). With their OK, unzip it and move the **whole unzipped folder**
   into `data\`. The result must be **one folder per export directly under
   `data\`**, named `<accountid>_<name>_<YYYYMMDDHHMM>` as CattleMax made it, with
   the CSVs inside. If unzipping creates a folder inside a folder, move the inner
   one up. Don't rename it, and don't touch the CSVs.
3. Repeat for every herd and every export they have. Several herds side by side
   is fine.
4. Confirm with `uv run python -m cattlemax.check_install` if uv is installed;
   otherwise list the folders in `data\`. Show them the herds found.

Everything in `data\` stays on their computer; git is set up to ignore it.

## Step 5 - Hand over

Say what is done, then start the `setup-herd` skill. It installs the rest (uv,
Python, packages) in one ask, walks them through approving the calving seasons,
and writes the first report. `GETTING_STARTED.md` in the repository is the written
version of all this, for them to keep.
