# Getting started with CattleMax Explorer

CattleMax Explorer turns CattleMax herd exports into checked tables and a herd report you can open
in any web browser. You work through it with **Claude Code**: Claude runs the steps, and you approve
the ones that need a person's judgment.

Your herd data stays on your computer. It is never uploaded to GitHub.

---

## 1. What you need

- A Windows computer.
- **Claude Code**: the Claude desktop app (Code tab) or the `claude` command in a terminal.
- **Git**, to download the repository. No GitHub account is needed.
- One or more CattleMax exports (see step 3).

You do **not** need to install Python or anything else yourself. In step 4, Claude checks what is
missing and installs it all at once, after asking you.

### Let Claude walk you through it

If you have Claude Code but nothing else yet, paste this into Claude Code:

> Help me get set up to use CattleMax Explorer, a free tool on GitHub at
> https://github.com/LivestockVeterinaryResources/CattleMaxVetReports. One step at a time: check whether Git is installed and install it if
> not, then download the repository into C:\GIT. Then tell me to open that folder in Claude Code
> and type /get-started.

Once the repository is downloaded and open in Claude Code, type `/get-started` at any point. It
picks up where you are, helps you put your herd data in place, and hands over to `/setup-herd`.

## 2. Download the repository

Run this in a terminal from the folder where you keep projects, for example `C:\GIT`:

```powershell
git clone https://github.com/LivestockVeterinaryResources/CattleMaxVetReports.git
```

Then open the `CattleMaxVetReports` folder in Claude Code. To get updates later, run `git pull` in that folder.

## 3. Put your herd data in `data\`

**Export the data from CattleMax.** You need **administrator** access to the herd's CattleMax
account.

![Where to export your data in CattleMax](reference/cattlemax_export_steps.png)

1. Click the **gear** icon at the top left, next to your picture.
2. Scroll down to **Account Data Export**.
3. Click **Create Account Data Export**.

CattleMax then **emails you** a download link, usually within a few minutes.

**Put it in `data\`.**

1. Click the link in the email to download the export. It is a zip file, usually saved in
   Downloads.
2. **Unzip** it.
3. Move the **whole unzipped folder** into the repository's `data\` folder. Keep the name CattleMax
   gave it, which looks like `12345_farm_name_202610131400`:
   - the first number is the herd's **account id**;
   - the last 12 digits are the date and time of the export.

   The folder must sit directly in `data\`, with the CSV files inside it. If unzipping made a
   folder inside a folder, use the inner one.
4. Repeat for every herd, and every export of each herd, that you want to use.

Claude can do steps 2 and 3 for you. Tell it where the zip is.

```
CattleMaxVetReports\
  data\
    12345_farm_name_202610131400\     <- one export (about 55 CSV files inside)
    67890_other_farm_202604100630\    <- another herd
    67890_other_farm_202508060705\    <- an older export of the same herd
```

- Any number of herds and exports can sit side by side. Keep the older exports: they are used to
  track changes over time.
- Don't rename the folders or edit the CSV files.
- Zip files are not read. Unzip each export into its own folder directly under `data\`.
- Everything in `data\` stays on your computer. Git is set up to ignore it.

## 4. Set up a herd

In Claude Code, type:

```
/setup-herd
```

Claude walks you through three phases.

1. **Install.** Claude checks your computer and lists anything missing, then asks once before
   installing it all.
2. **Data setup.**
   - If `data\` holds more than one herd, Claude asks which one to set up.
   - Claude checks that the export has every file and column it reads.
   - **You approve the calving seasons.** Claude finds the herd's calving seasons from its birth
     dates and shows you a picture of them. Nothing season-based is built until you approve.
     Seasons with only a few calves, and birth dates after the export date, are pointed out for
     you to look at. They are never dropped or changed.
   - Claude builds the tables.
   - You review the list of records that were left out, and why. Nothing is ever dropped without
     being listed.
3. **Reports.** Claude writes the herd report.

You only do this once per herd. When a herd has a newer export, run `/setup-herd` again, and you
approve that export's seasons.

## 5. Open the report

The report is saved in `reports\`, named `herd_inventory_<account id>_<export date>.html`. It is
a single file: open it in a browser, or email it as an attachment. It shows:

- the head count by **stage** for each month: nursing calves, weaned calves, growing, bred
  heifers, cows and breeding bulls;
- the animals sold and the animals that died each month;
- every animal left out of the counts, and why;
- a check against CattleMax's own Active count.

Every chart has a table under it. Hover over a chart to read its values.

For the stage definitions, ask Claude "what are the animal stages?" It will show the picture in
`reference/stage_timeline.svg`.

## 6. Ask Claude anything

You can ask in plain English, for example:

- "How many cows did we have in March 2025?"
- "Rebuild the report for herd 12345."
- "Why are some animals left out of the counts?"

To pick a herd, give its account id, the first number in its folder name. Claude uses that herd's
newest export.

---

## Good to know

- **The herd's name** at the top of the report comes from the export folder name. To show the farm's
  proper name, ask Claude to add it to `config/herds.csv`.
- **Don't commit herd data.** Rendered reports and everything in `data\` stay out of git
  automatically. If you change the code and commit, check what you are committing first.
- **Something stopped?** The tool stops rather than guess when an answer would be wrong, for
  example if the seasons aren't approved or a column is missing. It tells you why and what to do
  next. Ask Claude about the message.
- More detail: [data/README.md](data/README.md) covers the data folder, and [CLAUDE.md](CLAUDE.md)
  explains how the tool works.
