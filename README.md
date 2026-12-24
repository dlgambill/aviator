# Aviator

**Press one button and let AI work out the best slicer settings for the model in front of you.**

Aviator is a free plugin for OrcaSlicer. Open a model, press **Flight**, and the AI you choose (Claude, Gemini or OpenAI, with your own API key) studies the model: what it is, how it will be used, what matters most for this print and what could make it fail. Then it picks the settings for this model, explains each one, and lets you tick the ones you want. Aviator also keeps an optimized copy in a library folder, so the next time you print that model the settings are already done, with no second AI call.

> **Public beta.** Aviator works and is in daily use, but it is new. Read the settings sheet before you apply it, and please [report problems](../../issues) with your OrcaSlicer version and the message the panel showed. See [What has been tested](#what-has-been-tested).

<!-- SCREENSHOT SLOT 01: docs/screenshots/01-hero.png
![Aviator docked beside OrcaSlicer's 3D view, showing a finished settings sheet](docs/screenshots/01-hero.png)
-->
> 📷 **Screenshot to come:** Aviator docked beside OrcaSlicer's 3D view with a finished settings sheet.

- **One file, nothing else to install.** The plugin is a single Python file that runs inside OrcaSlicer, using only Python's standard library.
- **Your key, your account.** Aviator has no server and collects nothing. It talks only to the AI provider you choose.
- **You stay in control.** Every change is a normal, unsaved edit to your presets. You can see it, revert it, or save it.
- **Other slicers too.** Snapmaker Orca, Bambu Studio, Flash Studio and OrcaSlicer before 2.5 have no plugin system, so there is a small [companion program](#aviator-for-other-slicers-the-companion) that does the same from outside the slicer.

## Contents

- [Quick start](#quick-start)
- [Get an API key](#get-an-api-key)
- [AI free choice or house rules](#ai-free-choice-or-house-rules)
- [Flight, step by step](#flight-step-by-step)
- [The optimized library](#the-optimized-library)
- [Cost](#cost)
- [Privacy and where your key is stored](#privacy)
- [What has been tested](#what-has-been-tested)
- [Aviator for other slicers (the companion)](#aviator-for-other-slicers-the-companion)
- [Troubleshooting](#troubleshooting)

## Quick start

1. **Get an API key** from Anthropic, Google or OpenAI ([how](#get-an-api-key)). Anthropic and OpenAI need a few dollars of prepaid credit; Google has a free tier.
2. **Download `aviator.py`** from the [Releases page](../../releases). Keep the file name exactly `aviator.py`.
3. **Install it in OrcaSlicer 2.5.4 or newer:** main menu, **Plugins**, the arrow next to **Browse plugins**, **Install local plugin**, pick `aviator.py`, tick **Activate**, and allow the permission prompts ([details](#install)).
4. **Paste your key:** in the Aviator panel, open **Settings**, choose your provider, paste the key, press **Test key**, then **Save**.
5. **Open a model and press Flight.** Read the sheet, untick anything you don't want, press **Apply**.

That's it. Out of the box there are no house rules, so the AI decides every setting from its analysis of the model, inside the safety limits of your printer and filament. If you always want some settings the same, see [house rules](#ai-free-choice-or-house-rules).

## Requirements

- **OrcaSlicer 2.5.4 or newer** on Windows, macOS or Linux. Aviator uses OrcaSlicer's Python plugin system, which first shipped in 2.5; 2.5.4 is the version it is tested on.
- **An API key** for Claude (Anthropic), Gemini (Google) or OpenAI. Each flight is a paid call billed by your provider; the one measured so far cost about $0.06 with Claude Opus 5.6 (see [Cost](#cost)).
- Using **Snapmaker Orca, Bambu Studio, Flash Studio (Orca-Flashforge) or OrcaSlicer before 2.5?** The plugin cannot load there. Use the [companion](#aviator-for-other-slicers-the-companion) instead.

## Install

1. Download `aviator.py` from the [Releases page](../../releases) (or [build it yourself](#building-a-package)). **Keep the file name `aviator.py`.** OrcaSlicer ties the plugin's saved settings and permissions to the file name, so a renamed copy starts from scratch.
2. In OrcaSlicer, open the main menu and choose **Plugins**. Use the arrow next to **Browse plugins**, choose **Install local plugin**, and select `aviator.py`.

   <!-- SCREENSHOT SLOT 02: docs/screenshots/02-install-local-plugin.png
   ![OrcaSlicer's Plugins dialog with the Install local plugin menu open](docs/screenshots/02-install-local-plugin.png)
   -->
   > 📷 **Screenshot to come:** the Plugins dialog with **Install local plugin** highlighted.

3. Tick **Activate**. OrcaSlicer asks once to allow what Aviator needs, and it asks for nothing else:
   - **Network access to your AI provider's API**, the only place Aviator connects to (api.anthropic.com until you pick another provider);
   - **The library folder**, to read and write the optimized copies inside it (and create it if it is not there yet);
   - **Starting threads**, so the panel can open by itself when OrcaSlicer starts. This one is asked only while **Open Aviator when Orca starts** is on (the default).

   <!-- SCREENSHOT SLOT 03: docs/screenshots/03-permissions.png
   ![OrcaSlicer asking to allow Aviator's network host and library folder](docs/screenshots/03-permissions.png)
   -->
   > 📷 **Screenshot to come:** OrcaSlicer's permission prompt for Aviator.

4. The Aviator panel docks beside the 3D view. From now on it opens by itself every time OrcaSlicer starts, so you never need the Plugins dialog again. Close the panel to put it away until the next start; the run arrow ▷ next to **Aviator** in the Plugins dialog brings it back. To stop it opening at start, set **Open Aviator when Orca starts** to **No** in Settings.

**Updating:** install the new `aviator.py` the same way, with the same file name. Your settings, key and library stay. If a new version needs a new permission, OrcaSlicer asks once.

## Get an API key

Aviator uses your own account with an AI provider. You need a key from **one** of them; you can add the others later and switch at any time. Each provider keeps its own key and model in Aviator, so switching back and forth never means retyping.

A key is a password for your account: anyone with it can spend your credit. Don't share it or post it in an issue, and set a spending limit (links below) so a mistake can never cost more than you chose.

**API billing is separate from chat subscriptions.** A Claude Pro, ChatGPT Plus or Gemini app subscription does not pay for API calls. The API is billed on its own, per use.

### Claude (Anthropic)

1. Sign in or create an account at the [Claude Console](https://platform.claude.com/).
2. Add prepaid credit on the [Billing page](https://platform.claude.com/spending/billing). The minimum purchase is $5.
3. Open [API keys](https://platform.claude.com/keys/api-keys) and click **Create key**. If the dialog offers other ways to connect first, choose **Somewhere else**. Give it a name such as "Aviator".
4. Copy the key (it starts with `sk-ant-`). The Console shows it **only once**; if you lose it, make a new one.

Anthropic's own guide: [Get your Claude API key](https://platform.claude.com/docs/en/get-api-key). How billing works: [paying for API usage](https://support.claude.com/en/articles/8977456).

### Gemini (Google)

1. Sign in with a Google account at [Google AI Studio](https://aistudio.google.com/).
2. Open [API keys](https://aistudio.google.com/apikey) and create a key. Google puts it in a Google Cloud project for you.
3. Copy the key.

New accounts start on Google's **free tier**, with daily limits per model. Free-tier prompts may be used by Google to improve its products; to keep yours out of that and lift the limits, set up billing on the [Billing page](https://aistudio.google.com/billing) (a prepayment of at least $5). You can set a monthly spend cap on the project's Spend page in AI Studio. Google's own guides: [Using Gemini API keys](https://ai.google.dev/gemini-api/docs/api-key) and [Billing](https://ai.google.dev/gemini-api/docs/billing).

### OpenAI

1. Sign in or create an account at the [OpenAI Platform](https://platform.openai.com/).
2. Add credit on the [Billing page](https://platform.openai.com/settings/organization/billing/overview). Aviator needs API credit; a ChatGPT subscription does not cover it.
3. Open [API keys](https://platform.openai.com/api-keys) and create a new secret key named "Aviator".
4. Copy the key (it starts with `sk-`). It is shown only once.

You can set a monthly limit for the whole account on the [Limits page](https://platform.openai.com/settings/organization/limits), or for just this key by editing it on the API keys page. OpenAI's own guides: [Developer quickstart](https://developers.openai.com/api/docs/quickstart) and [Spend limits](https://developers.openai.com/api/docs/guides/spend-limits).

### Put the key in Aviator

1. In the Aviator panel, click **Settings** (top right).
2. Choose your **AI provider**.
3. Paste the key into **API key**.
4. Press **Test key**. Aviator sends a one-word request and tells you whether the key works.
5. Choose a **Model** (the recommended one is selected for you) and press **Save** at the bottom.

<!-- SCREENSHOT SLOT 04: docs/screenshots/04-settings-key.png
![Aviator Settings with provider, a masked API key, Test key and Model](docs/screenshots/04-settings-key.png)
-->
> 📷 **Screenshot to come:** Settings with the provider, a masked key and a successful **Test key**.

The first time you use a provider you have not used before, OrcaSlicer asks once to let Aviator reach that provider's host. Allow it, then press **Fly again with a fresh answer**.

| Provider | Models offered (recommended first) | Host Aviator connects to | Environment variable |
| --- | --- | --- | --- |
| Claude (Anthropic) | Sonnet 5.5, Sonnet 5.6, Haiku 5.5 (cheapest), Opus 5.6 (most thorough) | api.anthropic.com | `ANTHROPIC_API_KEY` |
| Gemini (Google) | 3.8 Flash, 3.5 Flash-Lite (cheapest), 4 Argon (most thorough) | generativelanguage.googleapis.com | `GEMINI_API_KEY` or `GOOGLE_API_KEY` |
| OpenAI | GPT-6.2 Sol, GPT-6.1 Terra (faster), GPT-6 Luna (cheapest), GPT-6.3 Astra (most thorough) | api.openai.com | `OPENAI_API_KEY` |

Choose **Other model name...** to use any other model the provider offers, spelled exactly as the provider lists it.

**Rather not save the key?** Set the environment variable from the table before starting OrcaSlicer and leave the key field empty. A key saved in Settings wins over the environment. See [Privacy](#privacy) for why you might prefer this.

## AI free choice or house rules

This is the one choice worth thinking about before your first flight.

**AI free choice (the default).** With every house rule left blank, the AI analyzes each model and decides every setting for it: layer height, walls and skins, infill, supports, brim and adhesion, seam and ironing, speeds and material settings. A display piece gets fine layers and a careful seam; a bracket gets more walls and stronger infill; a tall, thin part gets a brim. Your current profile is only the starting point it compares against, not something it tries to keep. This is how Aviator is meant to be used, and how it ships.

**House rules.** If there are settings you always want the same, whatever the model, set them in **Settings > House rules**. The AI is told about them and works inside them, and Aviator enforces them in code after it answers, so a house rule always wins over the AI. Everything you leave blank is still the AI's choice. Typical reasons:

- you run a print farm and want every job to use the same infill and prime tower;
- you have tuned something for your printer (seam position, support type, support top gap) and don't want it touched;
- you never print below a certain layer height, to keep print times down.

**Safety limits always apply**, with or without house rules. They are not preferences; you can't turn them off:

- Only a fixed list of settings can be applied, and every value must pass a type and range check. Anything else the AI suggests is shown as advice for you to set by hand.
- Speeds, layer heights and nozzle temperatures stay inside your printer's and filament's limits (read from your active OrcaSlicer presets). A value outside them is capped, and the row says so.
- A per-filament value (temperatures, fans) is applied only when every slot holds the same material.
- Supports the designer painted stay on.
- Flexi and articulated models keep the designer's support settings (supports would fuse the joints). A model with Flexi or Articulated in its name counts, and so does a model from any designer on your **Flexi designers** list.

| | AI free choice | House rules |
| --- | --- | --- |
| Who decides | The AI, for every setting | You, for the settings you fill in; the AI for the rest |
| Set up | Nothing to do | Settings > House rules, then **Save** |
| Best for | Getting the best result for each model | Consistency across many prints, or settings you have already tuned |
| Safety limits | Always | Always |

### The house rules you can set

Each one is off while blank.

| Rule | What it does |
| --- | --- |
| **Infill %** | Fixed infill density, unless the AI marks the part as structural (it carries a load, takes a screw, clips or hangs something); then it may go higher, never lower. |
| **Infill pattern** | Always this pattern. |
| **Min layer height (mm)** | Layers never thinner than this. |
| **Prime tower** | Always on or always off, with optional **Prime volume**, **Tower rib length** and **Tower brim**. |
| **Part brim gap (mm)** | When a part gets a brim, it is outer only, with this gap. The AI still decides whether a part needs a brim and how wide. |
| **Idle head temp (C)** | What a parked tool head holds while another prints (printers with more than one head). |
| **Supports** | **AI suggests changes** (blank): the AI may suggest support changes, and your project's support setting is the starting point. **Follow the AI**: the AI decides on or off for every model (flexi models get none). |
| **Settings fixed for every file** | Pin individual settings, such as layer height, seam position, ironing, walls, top and bottom layers, support type, support top gap, brim type or speeds. |
| **Flexi designers** | Models by these designers keep their support settings. |

<!-- SCREENSHOT SLOT 08: docs/screenshots/08-house-rules.png
![The House rules section of Aviator's Settings, blank, with the preset menu](docs/screenshots/08-house-rules.png)
-->
> 📷 **Screenshot to come:** the **House rules** section, blank (AI free choice), with the preset menu.

**Presets.** The menu above the rules fills in a ready-made set; nothing changes until you press **Save**:

- **None - the AI decides, inside the safety rules** clears every rule (back to AI free choice).
- **Print farm (multi-head printers)**: 12% gyroid infill, 0.16 mm minimum layer, prime tower on, outer-only brims with a 0.2 mm gap, parked heads at 220 C, the AI decides supports (tree supports from the bed only), seams at the back, and a starter list of flexi designers.
- **Version 0.3 defaults**: the fixed rules early versions used (12% gyroid, 0.16 mm minimum layer, 0.2 mm brim gap).

Settings refuses rules that can't work together, such as a fixed layer height under your minimum layer height, and says which to clear.

## Flight, step by step

Press **Flight** with a project open. The panel shows each step as it goes:

1. **Read the plate.** Aviator saves a copy of the open project (unsaved changes included) into its own working folder. Your project file is never touched.
2. **Measure the model.** Plate size, the tallest part against its base, steep and mild overhangs, floating undersides, bed contact, flat tops and gentle slopes (where layer lines show), how finely the mesh is detailed, how much of the solid is skin versus infill, the smallest part, painted colors and painted supports.
3. **Check your library.** If this model is already in your library, its saved answer is reused for free.
4. **Ask the AI.** A short text summary of the measurements, the plate picture OrcaSlicer rendered, your current settings, and the printer and filaments you have selected go to your provider.
5. **The AI analyzes, then decides.** It first works out what the object is, how it will be used, what matters most and what could make it fail. Then it decides every area from that analysis.
6. **Check the answer.** Every suggestion passes the safety limits and your house rules, in code, before you see it.

<!-- SCREENSHOT SLOT 05: docs/screenshots/05-flight-progress.png
![The Flight steps in progress in the Aviator panel](docs/screenshots/05-flight-progress.png)
-->
> 📷 **Screenshot to come:** Flight in progress, with the steps ticking off.

You get a **settings sheet**:

- **Analysis** at the top: what the AI thinks the object is, its use, its priorities and its risks. If this is wrong (it took your bracket for a figurine), the rest will be too, so read it first.
- **The full plan**, one row per setting: current value, new value and a short reason. Settings that already match are listed as already set.
- **Warnings and tips**: what to watch, and orientation advice.

<!-- SCREENSHOT SLOT 06: docs/screenshots/06-analysis.png
![The Analysis section of a settings sheet](docs/screenshots/06-analysis.png)
-->
> 📷 **Screenshot to come:** the **Analysis** block on a real model.

<!-- SCREENSHOT SLOT 07: docs/screenshots/07-settings-sheet.png
![Settings sheet rows with from, to and reason, and the Apply button](docs/screenshots/07-settings-sheet.png)
-->
> 📷 **Screenshot to come:** the settings rows with their reasons and the **Apply** button.

Tick the rows you want and press **Apply**. They become normal unsaved edits to your active process and filament presets, so you can see them in OrcaSlicer, revert them, or save the preset. Then slice as usual.

**Fly again with a fresh answer** ignores saved answers and asks the AI again (one more call). Flight is also a script action, so you can start it from the Plugins dialog or a Speed Dial button.

**Target printer (optional).** By default Aviator works with whatever printer the project is set up for. If you pick a **Target printer** in Settings and a project was set up for a different one, Flight first converts a copy for your printer, keeping the designer's colors, walls, infill, supports and prime tower while taking your printer's speeds and temperatures. The first time, OrcaSlicer switches printers once so Aviator can save a template for it.

### Any printer, any filament

Aviator reads the machine and material from the presets active in OrcaSlicer: bed size and height, nozzle diameter, number of tool heads, filament changer or manual swaps, the printer's maximum speeds, accelerations and layer height range, and each filament's type, temperature range and maximum flow. That goes into the brief, and the answer is checked against it.

When a preset leaves a value out, Aviator assumes a conservative one (a 0.4 mm nozzle, 200 mm/s, a maximum layer height of 75% of the nozzle, a temperature range for the filament type) and lists what it assumed under **Watch**.

## The optimized library

- After **Apply**, a copy of the project with the new settings embedded is saved to your library folder, with a small `.aviator.json` note beside it: what changed (from, to and why), the AI's analysis, summary and warnings, the provider and model, the date, the printer, process and filaments, and the model's geometry fingerprint. Your own project file is never changed.
- The default folder is `Documents/Aviator Library` in your home folder (or `Aviator Library` in your home folder when there is no Documents folder). Choose another in Settings; OrcaSlicer then asks once for access to it.
- Each copy is a normal `.3mf` named after the project and the printer, so you can open it in OrcaSlicer directly. The **Library** list at the bottom of the panel shows every saved copy with its date and printer, and **Open** loads it.
- **Already optimized.** When you open a model that is already in the library, the panel says so and offers **Reuse its settings** (the saved answer, checked again against your current project and rules, with no AI call) or **Open saved copy**.
- The fingerprint uses only the geometry, so moving parts on the bed, reordering objects, adding copies or re-saving the file does not change it. Scaling or editing the mesh does.
- Saving the same model for the same printer again replaces its copy. A different model never overwrites another one, or a file you put there yourself.
- Turn off **Save to the library after Apply** in Settings to skip saving.

<!-- SCREENSHOT SLOT 09: docs/screenshots/09-already-optimized.png
![The panel saying this model is already optimized, with Reuse its settings and Open saved copy](docs/screenshots/09-already-optimized.png)
-->
> 📷 **Screenshot to come:** the "already in your library" notice with **Reuse its settings** and **Open saved copy**.

<!-- SCREENSHOT SLOT 10: docs/screenshots/10-library.png
![The Library list at the bottom of the Aviator panel](docs/screenshots/10-library.png)
-->
> 📷 **Screenshot to come:** the **Library** list.

## Cost

**Aviator is free. The AI is not.** Each flight is a paid call to the provider you chose, billed to your own account by that provider. Aviator never sees your bill and takes no cut.

**What we have measured:** about **$0.06 per flight** with Claude Opus 5.6, on two real multi-part models during testing (an earlier 0.6 build). That is the only figure measured so far. Your cost will differ with the model you pick, the file (more parts and detail mean a longer brief), and the version (0.7 and later ask the AI for a fuller plan, which can mean a longer answer).

**Prices per million tokens**, from each provider's own pricing page on 2026-12-24 (input / output, US dollars). Check the provider's page before you rely on them; providers change prices.

| Model in Aviator | Input | Output | Compared with the measured Opus flight |
| --- | --- | --- | --- |
| Claude Opus 5.6 (most thorough) | $4 | $20 | measured, about $0.06 |
| Claude Sonnet 5.5 (default) / Sonnet 5.6 | $2 | $10 | half the token price, so expect about half (not measured) |
| Claude Haiku 5.5 (cheapest) | $0.10 | $0.50 | one fortieth of the token price (not measured) |
| GPT-6.3 Astra (most thorough) | $8 | $40 | not measured |
| GPT-6.2 Sol (default) | $2 | $10 | not measured |
| GPT-6.1 Terra | $1 | $5 | not measured |
| GPT-6 Luna (cheapest) | $0.10 | $0.50 | not measured |
| Gemini 3.8 Flash (default) | $0.75, $1.50 from 2027-01-01 | $3.75, $7.50 from 2027-01-01 | not measured |
| Gemini 3.5 Flash-Lite (cheapest) | $0.30 | $2.50 | not measured |
| Gemini 4 Argon (most thorough) | not listed | not listed | not measured |

Sources: [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing), [OpenAI pricing](https://developers.openai.com/api/docs/pricing), [Gemini pricing](https://aistudio.google.com/docs/pricing). Different providers count tokens differently, so the same per-token price does not mean the same cost per flight. Gemini counts the model's "thinking" as output. On Google's free tier, Gemini 3.8 Flash and 3.5 Flash-Lite cost nothing within the daily limits (and free-tier prompts may be used by Google, see [Gemini](#gemini-google)).

**What costs a call and what doesn't:**

| Action | AI call? |
| --- | --- |
| **Flight** on a new model | Yes, one call |
| **Fly again with a fresh answer** | Yes, one more call every time |
| **Test key** | Yes, a one-word request (a tiny fraction of a cent) |
| **Flight** again on the same plate with the same settings | No, answered from the local cache |
| A model already in your library: **Reuse its settings** or **Open saved copy** | No |
| Opening Aviator, Settings, **Apply**, the library list | No |

**Estimates in the panel.** After a flight the panel shows an estimated cost, worked out from the token counts the provider reports and the prices in the table above, built into Aviator. For Gemini 3.8 Flash it switches to Google's higher price on 2027-01-01 by your computer's date. It shows none for Gemini 4 Argon (no price listed) or a model name you typed yourself, rather than guess. Built-in prices go out of date when a provider changes them; your provider's usage page is the real bill.

**Set a spending limit** so a mistake can never cost more than you chose:

- **Claude:** usage is paid from prepaid credit you buy on the [Billing page](https://platform.claude.com/spending/billing) (minimum $5), so with credit only, you can't spend more than you bought.
- **OpenAI:** set a monthly limit for the account on the [Limits page](https://platform.openai.com/settings/organization/limits), or a hard limit on just the Aviator key by editing it on the [API keys page](https://platform.openai.com/api-keys).
- **Gemini:** set a **Monthly spend cap** on the project's Spend page in [AI Studio](https://aistudio.google.com/). Google notes the cap can be overshot slightly because its billing runs about ten minutes behind.

## Privacy

What leaves your computer, and only when you press **Flight** (or **Test key**):

- **Sent to your AI provider:** the text summary of the measurements (sizes, overhang and contact figures, object and project names, the plate number), the plate preview image OrcaSlicer saved in the project, your current print settings, the printer and filament presets (names and the limits listed above) and your house rules. This goes straight from your computer to the provider's API over HTTPS, under your own account and that provider's data policy.
- **Never sent:** the model file or mesh itself, your other files, or anything to anyone other than the provider you chose. Aviator has no server of its own and collects nothing.

Where things are stored, all on your computer:

- **API keys** are saved in OrcaSlicer's plugin settings file, `orca_plugins/config.json` in OrcaSlicer's data folder (`%APPDATA%\OrcaSlicer` on Windows, `~/Library/Application Support/OrcaSlicer` on macOS, `~/.config/OrcaSlicer` on Linux). **They are stored there in plain text, not encrypted.** Anyone who can read your user account's files can read them. If that worries you, use the environment variable instead, set a spending limit on the key, and press **Remove saved key** in Settings when you stop using Aviator.
- Aviator's working copies, the answer cache and printer templates live in OrcaSlicer's private folder for the plugin (`orca_plugins/plugin_data/aviator/`).
- Optimized copies and their notes live in your library folder.

## What has been tested

Honest status for the beta:

- **Tested live:** the plugin in OrcaSlicer 2.5.4 on Windows with Claude: install, activation and permission prompts, and Flight with a live key on real models. Apply, the library and the panel opening at start are being checked in the same setup now.
- **Tested with mocked responses only:** Gemini and OpenAI. The requests follow each provider's documented API, but they have not yet been run with a live key. Reports welcome.
- **Not yet tested:** the plugin on macOS and Linux, OrcaSlicer versions other than 2.5.4.
- **Companion:** tested on Windows, where it found Snapmaker Orca, Bambu Studio, Flash Studio and OrcaSlicer, and its optimized copies opened and sliced in OrcaSlicer 2.4.2 and Snapmaker Orca 2.4.2. Not yet tested on macOS or Linux.
- **Offline test suite:** over 230 automated tests (`python -m pytest tests`).

### Limits

- The AI works from measurements and one rendered picture, not from the full mesh. It can miss things a person would see by turning the model around, so read the sheet before you apply it.
- Aviator measures the plate you have selected. A project with several plates is analyzed one plate at a time.
- Only the settings on Aviator's list can be applied automatically; anything else comes back as advice.
- The AI's answer can differ between runs and between providers. Your house rules and the safety limits are the parts that never vary.

## Aviator for other slicers (the companion)

The companion does what the plugin does for slicers that cannot load plugins: **Snapmaker Orca, Flash Studio / Orca-Flashforge, Bambu Studio, and OrcaSlicer before 2.5.** It is a separate small program. Instead of editing your presets inside the slicer, it writes an optimized copy of your project into the Aviator library with the new settings already in it, and opens that copy in your slicer.

It uses the same measurements, AI prompt, providers, safety rules, house rules and library as the plugin (it runs the plugin's own file, `aviator.py`, as its engine), so a model you optimized with one is recognized by the other.

<!-- SCREENSHOT SLOT 11: docs/screenshots/11-companion.png
![The Aviator companion window with a settings sheet](docs/screenshots/11-companion.png)
-->
> 📷 **Screenshot to come:** the companion window with a settings sheet.

### What you need

- **Python 3.12 or newer** from python.org (on Windows, tick "Add python.exe to PATH" and keep the "py launcher" option). Nothing else to install.
- `aviator-companion.pyz` from the [Releases page](../../releases) (or build it with `python tools/build.py`; it lands in `dist/`).
- An API key for Claude, Gemini or OpenAI, as for the plugin.

### Use it (Windows)

1. Save your model in your slicer as a project (**File > Save project as**, a `.3mf`), with the printer and filament you want selected.
2. Double-click `aviator-companion.pyz`, or run `py aviator-companion.pyz` in a terminal. The Aviator window opens.
3. **Settings**: choose the provider, paste your key, **Save**. Leave **Slicer program** blank to use the slicer Aviator finds, or paste the path of its `.exe` (for example `C:\Program Files\Snapmaker_Orca\snapmaker-orca.exe`).
4. **Choose file...**, pick the project, press **Flight**. You get the same settings sheet as the plugin: current value, new value and the reason for each change, plus what it will not change and why.
5. Untick anything you do not want and press **Apply ticked changes**. The copy is saved to your library folder (default `Documents\Aviator Library`) with a note of what changed. **Your own file is never changed.**
6. Press **Open in slicer**. The copy opens with the new values shown as edits to your presets, so you can see each one and revert it.

The next time you fly the same model (even renamed or moved on the bed), the companion recognizes it from the library and reuses the saved answer without asking the AI again. **Ask the AI again** forces a fresh answer.

### Command line

The same steps from a terminal (`py aviator-companion.pyz` on Windows, `python3 aviator-companion.pyz` elsewhere):

```
aviator-companion config set-key anthropic          # asks for the key without showing it
aviator-companion config set provider anthropic
aviator-companion fly "Benchy.3mf"                  # sheet, then: apply? open?
aviator-companion analyze "Benchy.3mf"              # sheet only (add --json for scripts)
aviator-companion apply "Benchy.3mf" --only brim_width,wall_loops --open
aviator-companion library                           # the optimized copies
aviator-companion open "Benchy"                     # a library copy, in your slicer
aviator-companion slicers                           # which slicers it found
aviator-companion config show                       # settings (keys are never printed)
aviator-companion config set house.infill 12        # a house rule; "config set" lists them all
aviator-companion config set preset farm            # a ready-made set of house rules
```

`apply` reuses the answer `analyze` got, so the second step costs nothing.

**STL and STEP files.** The companion can ask a slicer's own command line to make a project from a model file. Tell it once which printer, process and filament presets to use, by the name your slicer shows or by the preset's `.json` file:

```
aviator-companion config set-presets --machine "My U1" --process "0.20mm Standard @Snapmaker U1 (0.4 nozzle)" --filament "My PLA"
aviator-companion fly "part.step"
```

- A preset you saved yourself only stores what you changed, plus the name of the preset it builds on. The slicer's command line can't follow that chain, so Aviator does: it looks the chain up in the slicer's own folders (your presets, the system presets, the profiles the slicer ships with) and hands the command line complete copies.
- The slicer runs in a temporary folder of Aviator's own, so its log file (`00000.log`) never lands in your folder. When it refuses, the companion reads the reason from that log and tells you in plain words, for example "the process preset is not made for this printer", or that the file was saved by a newer slicer version than the command line understands.
- **Save your work in the slicer first.** Once, during testing, an open Snapmaker Orca window closed a few minutes after the companion ran Snapmaker Orca's command line. It is not proven that the two are linked, but until that is ruled out the companion checks whether that slicer is open before it runs its command line (Windows: `tasklist`; macOS: `ps`; Linux: `/proc`), warns you, and goes on only when you say so (the window asks; the command line asks in a terminal and needs `--yes` in a script). Save your project in the slicer, or close it, before you say yes.
- **If the slicer's command line crashes** (Snapmaker Orca 2.4.2's does on every model import), Aviator tries another installed slicer's command line with the same complete presets. It keeps that project only if it kept every one of your preset's settings, and the project is still opened in your own slicer. If no other slicer can do that, Aviator tells you to open the model in your slicer, save it as a project (`.3mf`) and fly that. Saving a project yourself always works and is the most reliable path.

### Settings and keys

Settings live in one file in your user profile: `%APPDATA%\Aviator\companion.json` on Windows, `~/Library/Application Support/Aviator/companion.json` on macOS, `~/.config/aviator/companion.json` on Linux. The answer cache and imported projects sit beside it.

**Your API keys are stored in that file in plain text, not encrypted.** Anyone who can read your user account's files can read them. On macOS and Linux the file is readable by you only; on Windows it has your profile folder's permissions. If that worries you, set `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` or `OPENAI_API_KEY` in your environment instead and leave the key out of Settings.

The companion's settings are separate from the plugin's; set the key and house rules in each. What leaves your computer is the same as for the plugin (see [Privacy](#privacy)).

### Slicers it finds

| Slicer | Windows | macOS | Linux |
| --- | --- | --- | --- |
| Snapmaker Orca | `Program Files\Snapmaker_Orca\snapmaker-orca.exe` | `/Applications/Snapmaker Orca.app` | `snapmaker-orca` on the PATH, AppImage in ~/Applications or ~/Downloads |
| Flash Studio / Orca-Flashforge | `Program Files\Flash Studio\flash-studio.exe`, `Program Files\Orca-Flashforge\orca-flashforge.exe` | `Flash Studio.app`, `Orca-Flashforge.app` | on the PATH, AppImage |
| Bambu Studio | `Program Files\Bambu Studio\bambu-studio.exe` | `BambuStudio.app` | `bambu-studio`, flatpak, AppImage |
| OrcaSlicer | `Program Files\OrcaSlicer\orca-slicer.exe` | `OrcaSlicer.app` | `orca-slicer`, flatpak, AppImage |

If yours is elsewhere, set it: `config set slicer "<path>"` (or Settings in the window). The companion opens a copy in the slicer the project came from when that one is installed.

**Settings a slicer does not have are never written.** Each project carries the full list of settings its slicer knows, and the companion only writes a setting that is on that list. On top of that, a small table lists what Aviator knows to be missing in each slicer (for example Bambu Studio has no idle temperature for parked tool heads). Such a row shows under **Not applied** with the reason.

## Troubleshooting

- **Aviator does not appear after installing.** Check that you are on OrcaSlicer 2.5.4 or newer, that the file is named exactly `aviator.py`, and that **Activate** is ticked in the Plugins dialog.
- **The panel did not open at start.** OrcaSlicer asks once to let Aviator start threads; if you said No, open the panel with ▷ in the Plugins dialog, or allow it under the plugin's permissions there. Also check **Open Aviator when Orca starts** in Settings.
- **"Could not reach" the provider after switching providers.** OrcaSlicer asks once for each new host. Allow it, then press **Fly again with a fresh answer**.
- **Test key fails.** Copy the key again (no spaces at either end), check the provider in Settings matches the key, and check you have credit or are inside the free-tier limits.
- **A row says the value was capped.** The AI asked for more than your printer or filament preset allows. Check the preset's limits if you think they are wrong.
- **Something else.** [Open an issue](../../issues) with your OrcaSlicer version, operating system, provider and model, and the message from the panel. Never paste your API key.

## Updating from "AI Settings Advisor"

Aviator was first released as **AI Settings Advisor**. OrcaSlicer keeps a plugin's settings under its file name and capability name, so the renamed plugin starts as a new plugin, and on its first load it copies over everything you saved in the old one: provider, API keys, models, house rules, flexi designers, target printer and library folder. Your library folder and its saved copies are not moved or changed.

1. Install `aviator.py` with **Install local plugin** (the old plugin can stay installed for now) and tick **Activate**. Allow the permission prompt; it names the same provider host and library folder you used before.
2. Open the Aviator panel and check Settings: your key should show as saved (ending in the same four characters) and your house rules should be filled in.
3. Once it looks right, remove **AI Settings Advisor** in the Plugins dialog. Removing it does not delete the saved settings Aviator copied.

The answer cache and printer templates are not carried over, so the first Flight on a project you analyzed before asks the AI again, and a target printer conversion may switch printers once to save its template again.

## Building a package

```
python tools/build.py
```

checks the plugin header OrcaSlicer reads (name, version, description, author), that the header version matches the code, that it declares no dependencies and imports only the Python standard library, and that it compiles. It then writes `dist/aviator.py`, the file you install, and `dist/aviator-<version>.zip` with the same file and this README for a download page, and `dist/aviator-companion.pyz`, the companion for other slicers (the same `aviator.py` plus the `aviator_companion` package, runnable with `python aviator-companion.pyz`). The installed plugin file must stay named `aviator.py`.

From a checkout you can also run the companion directly: `python -m aviator_companion --help`.

## Tests

```
python -m pytest tests
```

runs the offline tests (only pytest is needed; the provider tests mock every HTTP call, so no key or network is used). Point `AVIATOR_TESTDATA` at a folder of sample `.3mf` projects (default: `testdata/`, which is not in the repository) to include the real-file tests.

## License

<!-- DECISION FOR THE OWNER: choose a license before the repository goes public. -->
_License to be announced before the public release._ Until one is added, all rights are reserved by the author.
