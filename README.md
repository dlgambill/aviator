# Aviator

Aviator is a plugin for OrcaSlicer. Open a model, press **Flight**, and an AI model of your choice (Claude, Gemini or OpenAI, with your own API key) looks at the plate and tells you which slicer settings this particular model needs and why. You tick the changes you want and apply them. Aviator then keeps an optimized copy of the project in a library folder, so the next time you print that model the settings are already there.

It is one Python file with no dependencies. It runs inside OrcaSlicer and talks to nothing except the AI provider you pick.

## Requirements

- **OrcaSlicer 2.5.4 or newer.** Aviator uses OrcaSlicer's Python plugin system, which first shipped in 2.5.
- An API key for one of: Claude (Anthropic), Gemini (Google) or OpenAI. Each analysis costs you about one or two cents with the default models (see [Cost](#cost)).

**Not supported yet:** slicers based on OrcaSlicer or Bambu Studio that do not have OrcaSlicer's plugin system, such as Snapmaker Orca, Flash Studio and Bambu Studio. Aviator cannot load in them. A companion app for those slicers is planned but does not exist yet.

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
2. **Measure the model.** Plate size, the tallest part against its base, how much of the surface overhangs, floating undersides, bed contact, painted colors and painted supports.
3. **Check your library.** If this model is already in your library, its saved answer is reused for free.
4. **Ask the AI.** A short text summary of the measurements, the plate picture OrcaSlicer rendered, your current settings, and the printer and filaments you have selected go to your provider.
5. **Check the answer against your rules.** Every suggestion passes the safety rules and your house rules (below) in code before you see it.

You get a settings sheet: each suggested change with its current value, the new value and a short reason, plus warnings and orientation tips. Tick the rows you want and press **Apply**. They become normal unsaved edits to your active process and filament presets, so you can see them in OrcaSlicer, revert them, or save the preset.

Flight is also a script action, so you can start it from the Plugins dialog or a Speed Dial button.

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

A new install starts with no house rules. **Fill in** loads a ready-made set (for example **Print farm**, tuned for multi-head printers), and nothing changes until you press **Save**. Settings refuses rules that cannot work together, such as a fixed layer height under the minimum.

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

- Only OrcaSlicer 2.5.4 or newer. Forks without OrcaSlicer's plugin system (Snapmaker Orca, Flash Studio, Bambu Studio) are not supported yet.
- The AI works from measurements and one rendered picture, not from the full mesh. It can miss things a person would see by turning the model around, so read the sheet before you apply it.
- Aviator measures the plate you have selected. A project with several plates is analyzed one plate at a time.
- Only the settings on Aviator's list can be applied automatically; anything else comes back as advice.
- The AI's answer can differ between runs and between providers. Your house rules and the safety rules are the parts that never vary.
- It has been tested offline against OrcaSlicer's plugin interface; report problems with the OrcaSlicer version and the message from the panel.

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

checks the plugin header OrcaSlicer reads (name, version, description, author), that the header version matches the code, that it declares no dependencies and imports only the Python standard library, and that it compiles. It then writes `dist/aviator.py`, the file you install, and `dist/aviator-<version>.zip` with the same file and this README for a download page. The installed file must stay named `aviator.py`.

## Tests

```
python -m pytest tests
```

runs the offline tests (only pytest is needed; the provider tests mock every HTTP call, so no key or network is used). Point `AVIATOR_TESTDATA` at a folder of sample `.3mf` projects (default: `testdata/`, which is not in the repository) to include the real-file tests.

## License

No license has been chosen yet. Until one is added, all rights are reserved by the author.
