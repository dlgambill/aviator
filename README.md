# AI Settings Advisor for OrcaSlicer

An OrcaSlicer 2.5 plugin that looks at the plate you're about to slice and tells you which settings it actually needs. Then it applies the ones you pick.

It's the same idea as U1 Print Hub's "AI suggest" button, moved into the slicer so it works on whatever you have open.

## What it does

1. If the project was set up for a different printer, **Analyze plate** first makes a converted copy for your target printer (the Snapmaker U1 0.4 by default; change it in Settings). It keeps the designer's colors, walls, infill, supports and prime tower, takes the printer's own speeds and temperatures, and opens the copy in Orca. The first time, Orca switches printers once so the plugin can save a template for it. If the project uses more colors than your printer has heads, every color still comes across - you decide in Orca whether to merge colors, move parts to other colors, or print with filament swaps, and the AI points out which colors are closest.
2. **Analyze plate** saves a copy of your open project (unsaved changes included) into the plugin's own folder. Your project file is never touched.
3. It measures the plate: size, the tallest part against its base, how much of the surface overhangs, floating undersides, bed contact, painted colors and painted supports.
4. It sends a short summary of that, the plate picture Orca renders, your current settings and the filament in each slot to Claude using your own API key. The model file itself is never sent.
5. You get back a settings sheet with a reason for each change, plus anything to watch for and orientation tips. Speeds are always reviewed against the model and the filament's flow limit.
6. Tick the rows you want and click **Apply**. They go into your active process and filament presets as normal unsaved edits, so you can see them, revert them, or save the preset.

## Safety rules and house rules

**Safety rules** always apply, for everyone:

- Only a whitelist of settings can be applied, and every value has to pass a type and range check. One value per setting; a setting suggested twice is refused. Anything else the AI suggests is shown as advice for you to set by hand.
- A per-filament value (temperatures, fans) is only applied when every slot holds the same material.
- Supports the designer painted stay on.
- Flexi and articulated models keep the designer's support settings. A model with Flexi or Articulated in its name counts, and so does any designer on your flexi list.

**House rules** are your own preferences, set in Settings. Each one is off when blank, and all of them are enforced in code after the AI answers, not just requested in the prompt. A new install starts with none; **Fill in** loads a preset (for example the print farm rules from U1 Print Hub), and nothing changes until you press Save.

- Infill % (unless the AI says the part is structural) and infill pattern.
- Minimum layer height.
- Prime tower always on or always off, and its prime volume, rib length and brim.
- Part brim gap: when a part gets a brim, it is outer only with this gap. The AI still decides whether a part needs a brim and how wide.
- Idle temperature a parked tool head holds, for every filament.
- Supports: "Follow the AI" lets the AI turn supports on or off (flexi models get none, painted supports stay on).
- Settings fixed for every file, such as seam position, support type or support top gap.

Settings refuses house rules that cannot work together, such as a fixed layer height under the minimum.

## Install

1. Use OrcaSlicer 2.5 or newer.
2. Open the main menu, choose **Plugins**, use the arrow next to Browse plugins, pick **Install local plugin**, and select `ai_settings_advisor.py`.
3. Tick **Activate**. Orca asks once for network access to api.anthropic.com, which is the only place it connects to.
4. Click ▷ to open the panel, add your Anthropic API key in Settings, and analyze.

Your key stays on your computer in Orca's plugin settings. You can also set an `ANTHROPIC_API_KEY` environment variable instead.

## Cost

A typical analysis is about one to two cents with Claude Sonnet 5.5. If you analyze the same plate again with the same settings, the answer comes from a local cache for free. **Ask again** forces a fresh answer.

## Tests

`python -m pytest tests` runs the offline tests (only pytest needed; the plugin itself uses the Python standard library alone). Point `ADVISOR_TESTDATA` at a folder with sample 3MFs to include the real-file tests.
