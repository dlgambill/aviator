# Aviator (AI Settings Advisor) for OrcaSlicer

An OrcaSlicer 2.5 plugin that looks at the plate you're about to slice and tells you which settings it actually needs. Press **Flight**, pick the changes you want, and it applies them and keeps an optimized copy in your library. (In Orca's Plugins dialog it is still listed as AI Settings Advisor.)

It's the same idea as U1 Print Hub's "AI suggest" button, moved into the slicer so it works on whatever you have open.

## What it does

1. If you pick a **Target printer** in Settings and the project was set up for a different printer, **Flight** first makes a converted copy for that printer. By default there is no target: the plugin works with whatever printer the project is set up for. It keeps the designer's colors, walls, infill, supports and prime tower, takes the printer's own speeds and temperatures, and opens the copy in Orca. The first time, Orca switches printers once so the plugin can save a template for it. If the project uses more colors than your printer has heads, every color still comes across - you decide in Orca whether to merge colors, move parts to other colors, or print with filament swaps, and the AI points out which colors are closest.
2. **Flight** saves a copy of your open project (unsaved changes included) into the plugin's own folder. Your project file is never touched.
3. It measures the plate: size, the tallest part against its base, how much of the surface overhangs, floating undersides, bed contact, painted colors and painted supports.
4. It sends a short summary of that, the plate picture Orca renders, your current settings and the filament in each slot to the AI you chose (Claude, Gemini or OpenAI) using your own API key. The model file itself is never sent.
5. You get back a settings sheet with a reason for each change, plus anything to watch for and orientation tips. Speeds are always reviewed against the model and the filament's flow limit.
6. Tick the rows you want and click **Apply** (or **Cancel**). They go into your active process and filament presets as normal unsaved edits, so you can see them, revert them, or save the preset.
7. After Apply, a copy of the project with those settings embedded is saved to your **optimized library** (see below). Your own file is never changed.

The panel shows each step while it works: read the plate, measure the model, check your library, ask the AI, check the answer against your rules. **Fly again with a fresh answer** skips the library and the cache and asks the AI again.

Flight is also a script action, so you can start it from the Plugins dialog or a Speed Dial button. It opens the panel if it is closed.

## Optimized library

- The library is a folder you choose in Settings. The default is `Documents/Aviator Library` in your home folder (or `Aviator Library` in your home folder where there is no Documents folder).
- Each saved model is a normal `.3mf` you can open in Orca, named after the project and the printer, plus a `.aviator.json` note beside it: the settings that changed (from, to and why), the AI's summary and warnings, the provider and model, the date, the printer, process and filaments, and the model's geometry fingerprint.
- Saving the same model for the same printer again replaces its copy; a different model never overwrites another one, or a file you put there yourself.
- **Repeats.** When you open or add a model that is already in the library, the panel says so and offers **Reuse its settings** (the saved answer, checked against your current project and house rules, no AI call) or **Open saved copy**. Flight on a known model reuses the saved answer for free too. Opening the saved copy itself is recognized as well.
- The fingerprint looks only at the geometry: each mesh's set of vertices, rounded to a micron and taken from its own corner, so moving a part on the bed, reordering objects, adding copies or re-saving the file does not change it. Scaling or editing the mesh does.
- The **Library** list at the bottom of the panel shows every saved copy with its date and printer, and **Open** loads it in Orca.
- Turn **Save to the library after Apply** off in Settings to skip saving.

## Any printer, any filament

The plugin reads the machine and the material from the presets you have active in Orca: bed size and height, nozzle diameter, how many tool heads, whether one nozzle is fed by a filament changer or swaps by hand, the printer's max speeds, accelerations and layer height range, and each filament's type, temperature range and max flow. That goes into the brief the AI sees, and the answer is checked against it in code: a speed above the printer's max speed, a layer height outside the printer's range for that nozzle, or a nozzle temperature outside the filament's range is capped to the limit, and the row says so. Bed slingers, enclosed CoreXY printers, printers with a filament changer and tool changers all work the same way.

When a preset leaves a value out, the plugin uses a conservative one (a 0.4 mm nozzle, 200 mm/s, a max layer of 75% of the nozzle, a temperature range for the filament type) and lists what it assumed first under **Watch**. If the material is unknown and has no temperature range, nozzle temperatures are left for you to set.

## Safety rules and house rules

**Safety rules** always apply, for everyone:

- Only a whitelist of settings can be applied, and every value has to pass a type and range check. One value per setting; a setting suggested twice is refused. Anything else the AI suggests is shown as advice for you to set by hand.
- A per-filament value (temperatures, fans) is only applied when every slot holds the same material.
- Speeds, layer heights and nozzle temperatures stay inside the printer's and the filament's limits.
- Supports the designer painted stay on.
- Flexi and articulated models keep the designer's support settings. A model with Flexi or Articulated in its name counts, and so does any designer on your flexi list.

**House rules** are your own preferences, set in Settings. Each one is off when blank, and all of them are enforced in code after the AI answers, not just requested in the prompt. A new install starts with none; **Fill in** loads a preset (for example the print farm rules from U1 Print Hub), and nothing changes until you press Save.

- Infill % (unless the AI says the part is structural) and infill pattern.
- Minimum layer height.
- Prime tower always on or always off, and its prime volume, rib length and brim.
- Part brim gap: when a part gets a brim, it is outer only with this gap. The AI still decides whether a part needs a brim and how wide.
- Idle temperature a parked tool head holds, for every filament (printers with more than one head only).
- Supports: "Follow the AI" lets the AI turn supports on or off (flexi models get none, painted supports stay on).
- Settings fixed for every file, such as seam position, support type or support top gap.

Settings refuses house rules that cannot work together, such as a fixed layer height under the minimum.

## Install

1. Use OrcaSlicer 2.5 or newer.
2. Open the main menu, choose **Plugins**, use the arrow next to Browse plugins, pick **Install local plugin**, and select `ai_settings_advisor.py`.
3. Tick **Activate**. Orca asks once for network access to your AI provider's API (api.anthropic.com the first time), which is the only place it connects to, and for access to the library folder (read and write inside it, and creating it if it is not there yet). It asks for nothing else on your disk. If you pick another library folder later, Orca asks once for that folder; if a save says it was not allowed, answer Orca's prompt or allow it in the Plugins dialog's Permissions tab.
4. Click ▷ to open the panel, open Settings, pick your AI provider, add its API key, and press **Flight**.

## AI providers

| Provider | Key from | Default model | Host the plugin connects to |
| --- | --- | --- | --- |
| Claude (Anthropic) | console.anthropic.com | `claude-sonnet-5-5` | api.anthropic.com |
| Gemini (Google) | aistudio.google.com | `gemini-3.8-flash` | generativelanguage.googleapis.com |
| OpenAI | platform.openai.com | `gpt-6.2-sol` | api.openai.com |

Each provider keeps its own key and model, so you can switch back and forth without typing them again. Pick **Other model name...** to use any model the provider offers, spelled exactly as the provider lists it. When you switch to a provider you have not used yet, Orca asks once to let the plugin reach that provider's host; allow it and press **Fly again with a fresh answer**.

Your keys stay on your computer in Orca's plugin settings. You can also use an environment variable instead: `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` (or `GOOGLE_API_KEY`), or `OPENAI_API_KEY`. A key saved in Settings wins over the environment.

## Cost

A typical analysis is about one to two cents with Claude Sonnet 5.5 (GPT-6.2 Sol has the same per-token price). The panel shows an estimate for Claude and OpenAI models; for Gemini and custom model names it shows none rather than guess. If you analyze the same plate again with the same settings, the answer comes from a local cache for free. A model already in your library reuses its saved answer for free as well. **Fly again with a fresh answer** forces a fresh answer.

## Tests

`python -m pytest tests` runs the offline tests (the provider tests mock every HTTP call, so no key or network is needed) (only pytest needed; the plugin itself uses the Python standard library alone). Point `ADVISOR_TESTDATA` at a folder with sample 3MFs to include the real-file tests.
