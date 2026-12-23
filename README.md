# AI Settings Advisor for OrcaSlicer

An OrcaSlicer 2.5 plugin that looks at the plate you're about to slice and tells you which settings it actually needs. Then it applies the ones you pick.

It's the same idea as U1 Print Hub's "AI suggest" button, moved into the slicer so it works on whatever you have open.

## What it does

1. If the project was set up for a different printer, **Analyze plate** first makes a converted copy for your target printer (the Snapmaker U1 0.4 by default; change it in Settings). It keeps the designer's colors, walls, infill, supports and prime tower, takes the printer's own speeds and temperatures, and opens the copy in Orca. The first time, Orca switches printers once so the plugin can save a template for it. If the project uses more colors than your printer has heads, every color still comes across - you decide in Orca whether to merge colors, move parts to other colors, or print with filament swaps, and the AI points out which colors are closest.
2. **Analyze plate** saves a copy of your open project (unsaved changes included) into the plugin's own folder. Your project file is never touched.
3. It measures the plate: size, the tallest part against its base, how much of the surface overhangs, floating undersides, bed contact, painted colors and painted supports.
4. It sends a short summary of that, the plate picture Orca renders, your current settings and the filament in each slot to the AI you chose (Claude, Gemini or OpenAI) using your own API key. The model file itself is never sent.
5. You get back a settings sheet with a reason for each change, plus anything to watch for and orientation tips. Speeds are always reviewed against the model and the filament's flow limit.
6. Tick the rows you want and click **Apply**. They go into your active process and filament presets as normal unsaved edits, so you can see them, revert them, or save the preset.

## House rules

These are enforced in code, not just requested in the prompt. Change them or turn them off in Settings:

- Infill is 12% gyroid unless the AI says the part is structural (it holds a load, takes a screw, or clips onto something).
- Layer height never goes below 0.16 mm.
- Flexi and articulated models keep the designer's support settings. A model with Flexi or Articulated in its name counts, and so does any designer on your flexi list.
- Supports the designer painted stay on.
- A brim, when a part gets one, is outer only with a 0.2 mm gap from the part. The AI still decides whether a part needs a brim and how wide.
- Prime tower size (optional): set your own prime volume, rib length and tower brim.

Only a whitelist of settings can be applied, and every value has to pass a range check. Anything else the AI suggests is shown as advice for you to set by hand.

## Install

1. Use OrcaSlicer 2.5 or newer.
2. Open the main menu, choose **Plugins**, use the arrow next to Browse plugins, pick **Install local plugin**, and select `ai_settings_advisor.py`.
3. Tick **Activate**. Orca asks once for network access to your AI provider's API (api.anthropic.com the first time), which is the only place it connects to.
4. Click ▷ to open the panel, open Settings, pick your AI provider, add its API key, and analyze.

## AI providers

| Provider | Key from | Default model | Host the plugin connects to |
| --- | --- | --- | --- |
| Claude (Anthropic) | console.anthropic.com | `claude-sonnet-5-5` | api.anthropic.com |
| Gemini (Google) | aistudio.google.com | `gemini-3.8-flash` | generativelanguage.googleapis.com |
| OpenAI | platform.openai.com | `gpt-6.2-sol` | api.openai.com |

Each provider keeps its own key and model, so you can switch back and forth without typing them again. Pick **Other model name...** to use any model the provider offers, spelled exactly as the provider lists it. When you switch to a provider you have not used yet, Orca asks once to let the plugin reach that provider's host; allow it and press **Ask again**.

Your keys stay on your computer in Orca's plugin settings. You can also use an environment variable instead: `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` (or `GOOGLE_API_KEY`), or `OPENAI_API_KEY`. A key saved in Settings wins over the environment.

## Cost

A typical analysis is about one to two cents with Claude Sonnet 5.5 (GPT-6.2 Sol has the same per-token price). The panel shows an estimate for Claude and OpenAI models; for Gemini and custom model names it shows none rather than guess. If you analyze the same plate again with the same settings, the answer comes from a local cache for free. **Ask again** forces a fresh answer.

## Tests

`python -m pytest tests` runs the offline tests (the provider tests mock every HTTP call, so no key or network is needed) (only pytest needed; the plugin itself uses the Python standard library alone). Point `ADVISOR_TESTDATA` at a folder with sample 3MFs to include the real-file tests.
