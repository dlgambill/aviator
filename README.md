# Aviator

Aviator is a plugin for OrcaSlicer. Open a model, press **Flight**, and an AI model of your choice (Claude, Gemini or OpenAI, with your own API key) looks at the plate and tells you which slicer settings this particular model needs and why. You tick the changes you want and apply them. Aviator then keeps an optimized copy of the project in a library folder, so the next time you print that model the settings are already there.

It is one Python file with no dependencies. It runs inside OrcaSlicer and talks to nothing except the AI provider you pick. For slicers without a plugin system there is a companion program that does the same from outside the slicer ([see below](#aviator-for-other-slicers-the-companion)).

## Requirements

- **OrcaSlicer 2.5.4 or newer.** Aviator uses OrcaSlicer's Python plugin system, which first shipped in 2.5.
- An API key for one of: Claude (Anthropic), Gemini (Google) or OpenAI. Each analysis costs you about one or two cents with the default models (see [Cost](#cost)).

**Other slicers:** Snapmaker Orca, Flash Studio (Orca-Flashforge), Bambu Studio and OrcaSlicer before 2.5 have no plugin system, so the plugin cannot load in them. Use the **Aviator companion** instead, a small program that runs beside your slicer: see [Aviator for other slicers](#aviator-for-other-slicers-the-companion).

## Install

1. Download `aviator.py` (or build it yourself, see [Building a package](#building-a-package)). Keep the file name `aviator.py`: OrcaSlicer ties the plugin's saved settings and permissions to the file name.
2. In OrcaSlicer, open the main menu and choose **Plugins**. Use the arrow next to **Browse plugins**, choose **Install local plugin**, and select `aviator.py`.
3. Tick **Activate**. OrcaSlicer asks once for two permissions:
   - network access to your AI provider's API (api.anthropic.com until you pick another provider), the only place Aviator connects to;
   - access to the library folder (read and write inside it, and create it if it is not there yet). Aviator asks for nothing else on your disk.
4. Click ▷ next to Aviator to open its panel on the right.

## Add your API key

Open **Settings** in the Aviator panel, choose a provider, paste its key and press **Save**. **Test key** sends a one-word request to check it.

| Provider | Get a key at | Default model | Host Aviator connects to |
| --- | --- | --- | --- |
| Claude (Anthropic) | console.anthropic.com | `claude-sonnet-5-5` | api.anthropic.com |
| Gemini (Google) | aistudio.google.com | `gemini-3.8-flash` | generativelanguage.googleapis.com |
| OpenAI | platform.openai.com | `gpt-6.2-sol` | api.openai.com |

Each provider keeps its own key and model, so you can switch back and forth without retyping them. Choose **Other model name...** to use any model the provider offers, spelled exactly as the provider lists it. The first time you use a provider you have not used before, OrcaSlicer asks once to let Aviator reach that provider's host; allow it and press **Fly again with a fresh answer**.

Instead of saving a key you can set an environment variable before starting OrcaSlicer: `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` (or `GOOGLE_API_KEY`), or `OPENAI_API_KEY`. A key saved in Settings wins over the environment.

## Flight

Press **Flight** with a project open. The panel shows each step as it goes:

1. **Read the plate.** Aviator saves a copy of the open project (unsaved changes included) into its own working folder. Your project file is never touched.
2. **Measure the model.** Plate size, the tallest part against its base, steep and mild overhangs, floating undersides, bed contact, flat tops and gentle slopes (where layer lines show), how finely the mesh is detailed, how much of the solid is skin versus infill, the smallest part, painted colors and painted supports.
3. **Check your library.** If this model is already in your library, its saved answer is reused for free.
4. **Ask the AI.** A short text summary of the measurements, the plate picture OrcaSlicer rendered, your current settings, and the printer and filaments you have selected go to your provider.
5. **The AI analyzes, then decides.** It first works out what the object is, how it will be used, what matters most for this print and what could make it fail (shown as **Analysis** at the top of the sheet). Then it decides every area for this model from that analysis: layers, walls and skins, infill, supports, adhesion, surface (seam, ironing), speeds and material settings. Your current profile is only the starting point it compares against, not something it tries to keep.
6. **Check the answer against your rules.** Every suggestion passes the safety rules and your house rules (below) in code before you see it.

You get a settings sheet: the full plan, each setting with its current value, the new value and a short reason (settings that already match are listed as already set), plus warnings and orientation tips. Tick the rows you want and press **Apply**. They become normal unsaved edits to your active process and filament presets, so you can see them in OrcaSlicer, revert them, or save the preset.

Flight is also a script action, so you can start it from the Plugins dialog or a Speed Dial button.

**Opens with OrcaSlicer.** The Aviator panel docks beside the 3D view by itself every time OrcaSlicer starts, so you never need the Plugins dialog. The first start after installing (or updating to 0.8.0), OrcaSlicer asks once to let Aviator start threads: say Yes, since the panel runs in a thread of its own when it opens at startup. Close the panel to put it away until the next start; the run arrow next to **Aviator** in the Plugins dialog brings it back. To turn this off, set **Open Aviator when Orca starts** to No in Settings.

**Target printer (optional).** By default Aviator works with whatever printer the project is set up for. If you pick a **Target printer** in Settings and a project was set up for a different one, Flight first converts a copy for your printer, keeping the designer's colors, walls, infill, supports and prime tower while taking your printer's speeds and temperatures. The first time, OrcaSlicer switches printers once so Aviator can save a template for it.

## The optimized library

- After **Apply**, a copy of the project with the new settings embedded is saved to your library folder, with a small `.aviator.json` note beside it: what changed (from, to and why), the AI's summary and warnings, the provider and model, the date, the printer, process and filaments, and the model's geometry fingerprint. Your own project file is never changed.
- The default folder is `Documents/Aviator Library` in your home folder (or `Aviator Library` in your home folder when there is no Documents folder). Choose another in Settings; OrcaSlicer then asks once for access to it.
- Each copy is a normal `.3mf` named after the project and the printer, so you can open it in OrcaSlicer directly. The **Library** list at the bottom of the panel shows every saved copy with its date and printer, and **Open** loads it.
- **Repeats.** When you open a model that is already in the library, the panel says so and offers **Reuse its settings** (the saved answer, checked again against your current project and rules, with no AI call) or **Open saved copy**.
- The fingerprint uses only the geometry, so moving parts on the bed, reordering objects, adding copies or re-saving the file does not change it. Scaling or editing the mesh does.
- Saving the same model for the same printer again replaces its copy. A different model never overwrites another one, or a file you put there yourself.
- Turn off **Save to the library after Apply** in Settings to skip saving.

## Any printer, any filament

Aviator reads the machine and the material from the presets active in OrcaSlicer: bed size and height, nozzle diameter, number of tool heads, filament changer or manual swaps, the printer's maximum speeds, accelerations and layer height range, and each filament's type, temperature range and maximum flow. That goes into the brief, and the answer is checked against it: a speed above the printer's maximum, a layer height outside the printer's range, or a nozzle temperature outside the filament's range is capped to the limit, and the row says so.

When a preset leaves a value out, Aviator assumes a conservative one (a 0.4 mm nozzle, 200 mm/s, a maximum layer height of 75% of the nozzle, a temperature range for the filament type) and lists what it assumed under **Watch**.

## Safety rules and house rules

**Safety rules** always apply:

- Only a fixed list of settings can be applied, and every value has to pass a type and range check. Anything else the AI suggests is shown as advice for you to set by hand.
- A per-filament value (temperatures, fans) is only applied when every slot holds the same material.
- Speeds, layer heights and nozzle temperatures stay inside the printer's and the filament's limits.
- Supports the designer painted stay on.
- Flexi and articulated models keep the designer's support settings. A model with Flexi or Articulated in its name counts, and so does a model from any designer on your flexi list.

**House rules** are your own preferences, set in Settings. Each is off when left blank, and all of them are enforced in code after the AI answers:

- infill percentage (unless the AI says the part is structural) and infill pattern;
- minimum layer height;
- prime tower always on or always off, with its prime volume, rib length and brim;
- brim gap: when a part gets a brim, it is outer only with this gap;
- idle temperature for a parked tool head (printers with more than one head);
- supports: "Follow the AI" lets the AI turn supports on or off;
- settings fixed for every file, such as seam position, support type or support top gap.

A new install starts with no house rules, and so does a settings file saved by version 0.3: the AI decides every setting from its analysis. House rules are only for settings you always want the same. **Fill in** loads a ready-made set (for example **Print farm**, tuned for multi-head printers), and nothing changes until you press **Save**. Settings refuses rules that cannot work together, such as a fixed layer height under the minimum.

## Privacy

What leaves your computer, and only when you press Flight (or Test key):

- **Sent to your AI provider:** the text summary of the measurements (sizes, overhang and contact figures, object and project names, the plate number), the plate preview image OrcaSlicer saved in the project, your current print settings, the printer and filament presets (names and the limits listed above) and your house rules. This goes straight from your computer to the provider's API over HTTPS, under your own account and that provider's data policy.
- **Never sent:** the model file or mesh itself, your other files, or anything to anyone other than the provider you chose. Aviator has no server of its own and collects nothing.

Where things are stored, all on your computer:

- **API keys** are saved in OrcaSlicer's plugin settings file, `orca_plugins/config.json` in OrcaSlicer's data folder (`%APPDATA%\OrcaSlicer` on Windows, `~/Library/Application Support/OrcaSlicer` on macOS, `~/.config/OrcaSlicer` on Linux). **They are stored there in plain text, not encrypted.** Anyone who can read your user account's files can read them. If that worries you, use the environment variable instead, use a key with a spending limit, and remove the key in Settings when you stop using Aviator.
- Aviator's working copies, the answer cache and printer templates live in OrcaSlicer's private folder for the plugin (`orca_plugins/plugin_data/aviator/`).
- Optimized copies and their notes live in your library folder.

## Cost

A typical analysis costs about one to two cents with Claude Sonnet 5.5 (GPT-6.2 Sol has the same per-token price). The panel shows an estimate for Claude and OpenAI models; for Gemini and custom model names it shows none rather than guess. Analyzing the same plate again with the same settings is answered from a local cache for free, and a model already in your library reuses its saved answer for free. **Fly again with a fresh answer** always asks the AI again.

## Limits

- The plugin needs OrcaSlicer 2.5.4 or newer. For other slicers use the companion (below).
- The AI works from measurements and one rendered picture, not from the full mesh. It can miss things a person would see by turning the model around, so read the sheet before you apply it.
- Aviator measures the plate you have selected. A project with several plates is analyzed one plate at a time.
- Only the settings on Aviator's list can be applied automatically; anything else comes back as advice.
- The AI's answer can differ between runs and between providers. Your house rules and the safety rules are the parts that never vary.
- It has been tested offline against OrcaSlicer's plugin interface; report problems with the OrcaSlicer version and the message from the panel.

## Aviator for other slicers (the companion)

The companion does what the plugin does for slicers that cannot load plugins: **Snapmaker Orca, Flash Studio / Orca-Flashforge, Bambu Studio, and OrcaSlicer before 2.5.** It is a separate small program. Instead of editing your presets inside the slicer, it writes an optimized copy of your project into the Aviator library with the new settings already in it, and opens that copy in your slicer.

It uses the same measurements, AI prompt, providers, safety rules, house rules and library as the plugin (it runs the plugin's own file, `aviator.py`, as its engine), so a model you optimized with one is recognized by the other.

### What you need

- **Python 3.12 or newer** from python.org (on Windows, tick "Add python.exe to PATH" and keep the "py launcher" option). Nothing else to install.
- `aviator-companion.pyz` (build it with `python tools/build.py`, it lands in `dist/`).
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
- **Save your work in the slicer first.** Once, on Danny's computer, an open Snapmaker Orca window closed a few minutes after the companion ran Snapmaker Orca's command line. It is not proven that the two are linked, but until that is ruled out the companion checks whether that slicer is open before it runs its command line (Windows: `tasklist`; macOS: `ps`; Linux: `/proc`), warns you, and goes on only when you say so (the window asks; the command line asks in a terminal and needs `--yes` in a script). Save your project in the slicer, or close it, before you say yes.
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

No license has been chosen yet. Until one is added, all rights are reserved by the author.
