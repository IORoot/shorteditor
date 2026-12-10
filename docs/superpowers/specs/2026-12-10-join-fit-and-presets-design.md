Status: ready-for-agent

# Join in order: size presets and more fit modes

## Problem Statement

The Join in order stage shapes every clip to one width and height, and the only choice for clips that don't match is Crop or Blur. To make a portrait, landscape or square video the user has to remember and type the pixel sizes (1080 by 1920 and so on). They also can't keep a whole clip in the frame on a plain background, or squash a clip to the exact size, so they have to work around the stage or accept a look they don't want.

The Fit control is a plain dropdown whose labels don't show what each mode does to a clip, so the user has to try a run to find out.

## Solution

The Join in order settings get a row of size preset buttons above Width and Height. Clicking one fills in both fields. Each button shows a small outline of the frame's shape, with a label and the size, so the result is clear before clicking. The Width and Height fields stay editable for any other size.

Fit becomes a row of icon buttons, each showing a wide clip inside a tall frame so the effect is visible. There are four modes:

- **Fill**: scales the clip up to cover the frame and cuts off the overflow. This is today's "crop".
- **Blur**: fits the whole clip in the frame over a blurred, enlarged copy of itself. This is today's behaviour, unchanged.
- **Fit**: fits the whole clip in the frame with solid bars of a colour the user picks.
- **Stretch**: squashes the clip to exactly the frame size, ignoring its shape.

A one-line caption under the row describes the selected mode. Stretch's caption warns that shapes will look distorted. When Fit is selected, a Bar colour field (a colour swatch plus a hex box) appears.

Pipelines saved before this change keep working and render the same.

## User Stories

1. As an editor, I want a Portrait preset button, so that I can set up a 9:16 video without typing 1080 and 1920.
2. As an editor, I want a Landscape preset button, so that I can set up a 16:9 video with one click.
3. As an editor, I want a Square preset button, so that I can set up a 1:1 video with one click.
4. As an editor, I want a Portrait 4:5 preset button, so that I can set up an Instagram feed video with one click.
5. As an editor, I want each preset button to draw a frame at its true shape, so that I can see what I'm choosing before I click.
6. As an editor, I want each preset button to show its name and its size, so that I know exactly what numbers it sets.
7. As an editor, I want clicking a preset to fill in both Width and Height, so that I don't have to type them.
8. As an editor, I want to keep editing Width and Height after choosing a preset, so that I can use a size that isn't in the list.
9. As an editor, I want the preset matching the current Width and Height to look selected, so that I can tell at a glance which shape the video will be.
10. As an editor, I want no preset to look selected when I've typed a custom size, so that the buttons never claim something untrue.
11. As an editor, I want typing a size that equals a preset to select that preset, so that the highlight always follows the numbers.
12. As an editor, I want presets to set only Width and Height, so that my frame rate, fit and loudness settings are left alone.
13. As an editor, I want the preset choice not to be saved separately, so that a saved pipeline is still just a width and a height.
14. As an editor, I want the presets in the pipeline editor, so that I can set the shape when I build a pipeline.
15. As an editor, I want the same presets when I change stage settings on a production, so that I don't learn two different controls.
16. As an editor, I want Fit shown as icon buttons instead of a dropdown, so that I can see what each mode does.
17. As an editor, I want a Fill option, so that the clip covers the whole frame with its edges cut off.
18. As an editor, I want my existing Crop setting to appear as Fill, so that nothing I saved changes meaning.
19. As an editor, I want a Blur option that behaves exactly as it does today, so that my existing pipelines render the same.
20. As an editor, I want a Fit option, so that the whole clip is visible in the frame with nothing cut off.
21. As an editor, I want to pick the bar colour for Fit, so that the bars match my brand or my content.
22. As an editor, I want Bar colour to start as black, so that Fit looks right without extra setup.
23. As an editor, I want a colour swatch that opens a colour picker, so that I can choose by eye.
24. As an editor, I want a hex box beside the swatch, so that I can paste an exact brand colour.
25. As an editor, I want the swatch and hex box to stay in sync, so that I never see two different colours.
26. As an editor, I want Bar colour hidden unless Fit is selected, so that the form only shows settings that matter.
27. As an editor, I want my chosen bar colour kept when I switch to another mode and back, so that I don't have to pick it again.
28. As an editor, I want a clear message if I type an invalid colour, so that a bad value doesn't reach a run.
29. As an editor, I want a Stretch option, so that I can force a clip to the exact frame size.
30. As an editor, I want a warning that Stretch distorts, so that I don't choose it by accident.
31. As an editor, I want a one-line caption describing the selected fit mode, so that I understand it without trying it.
32. As an editor, I want each fit button to show a wide clip inside a tall frame, so that the difference between modes is visible.
33. As an editor, I want the stage's summary line to say how it's configured (for example "Fill to 1080×1920"), so that I can read a pipeline at a glance.
34. As an editor, I want the summary to use the same names as the buttons (Fill, Blur, Fit, Stretch), so that the wording is consistent.
35. As an editor with existing pipelines, I want them to keep rendering the same video, so that this change doesn't alter finished work.
36. As an editor, I want a clip that already matches the frame to come out the same in every mode, so that the modes only matter when shapes differ.
37. As a developer, I want presets and fit labels to come from the stage's schema, so that the settings form stays generic and other stages can declare presets later.
38. As a developer, I want the server to reject an unknown fit value or a bad colour, so that a hand-edited or stale saved pipeline can't produce a broken render.

## Implementation Decisions

- **Fit values.** The Join in order stage's Fit setting has four values: `crop` (labelled Fill), `blur`, `contain` (labelled Fit) and `stretch`. `crop` and `blur` keep their names and behaviour, so no migration is needed. The new Fit mode is named `contain` to avoid `fit: "fit"`. The default stays `crop`.
- **Frame shaping per mode.**
  - Fill and Blur keep their current graphs.
  - Fit scales the clip down to the largest size that fits the frame, keeping its shape, then pads to the exact frame size with the bar colour, centred.
  - Stretch scales straight to the exact width and height, ignoring the aspect ratio.
  - All modes then go through the same frame-rate, sample-aspect and pixel-format steps as today.
- **Bar colour.** A new setting holding a six-digit hex colour with a leading `#`, defaulting to `#000000`. The server validates the format and refuses anything else. It is only used by Fit and is kept in the saved settings when another mode is selected.
- **Preset hint on Width and Height.** The stage's schema carries a list of presets on those fields, each with a label, a width and a height: Portrait 1080×1920, Landscape 1920×1080, Square 1080×1080 and Portrait 4:5 1080×1350. Width and Height stay ordinary integer settings with their current limits.
- **Fit option hint.** The schema carries a label and a one-line caption for each fit value. The preset hint and fit option hint extend how the schema describes a field, the same way the existing custom widget hint does. Icon artwork is web-side and keyed on the fit value.
- **Schema form.** The generic form gains two renderings: a field that declares presets draws the preset button row above its numbers, and a field with labelled options can be drawn as an icon button row. A field can declare that it is shown only while another field has a given value, which is how Bar colour appears only for Fit. A stage that declares none of this renders exactly as it does today.
- **Preset buttons.** One component draws a frame outline at the true aspect ratio from a width and height, with a label and the size underneath. The selected button uses the primary border used in other recent hover and active styles. A preset writes only Width and Height. It is selected whenever the current values match it, and nothing about it is stored.
- **Fit buttons.** The same button style, each with an icon showing a wide clip inside a tall frame for that mode. A caption under the row describes the selected mode. The Stretch caption warns about distortion.
- **Colour control.** A native colour swatch and a hex text box that stay in sync, with an inline message for an invalid hex.
- **Shared by both edit surfaces.** The pipeline editor and the production settings modal both use the same generic form, so presets, fit buttons and the colour control appear in both without separate work.
- **Summary line.** The stage summary shown in lists uses the button names: "Fill to …", "Blur to …", "Fit to …", "Stretch to …".
- **Docs.** The stage controls design spec describes Join in order as "Fit (crop or blurred background)". It should be updated to list the four modes and the bar colour.

## Testing Decisions

- A good test checks behaviour that a user or an output file shows, never how the code is arranged inside. These tests run the stage on real video and look at the result, and click buttons in the rendered form and read what the form now shows and what it would save.
- **Seam 1: server, the stage's settings and `JoinPieces.run`.** Give it small real clips of different shapes and check each fit mode:
  - the output has exactly the requested width and height in every mode;
  - Fit leaves bars of the chosen colour (check a corner pixel) and a clip that already matches the frame has no bars;
  - Stretch changes the picture shape without cropping (check opposite corners are still from the source);
  - `crop` and `blur` produce what they produced before;
  - an invalid colour or unknown fit value is refused, and a settings object saved before this change still loads;
  - the schema exposes the presets and fit options.
  This is a new kind of test for this stage. The nearest prior art is the stage tests in the production server tests, which use fake stages, so a small helper to generate test clips is needed.
- **Seam 2: web, the pipeline editor rendering a stage's schema.** This extends the existing editor tests. With a schema that declares presets and fit options:
  - clicking a preset changes Width and Height to its numbers and changes nothing else;
  - the matching preset shows as selected, and none is selected for a custom size;
  - choosing a fit mode updates the saved settings and its caption;
  - Bar colour appears only for Fit, the swatch and hex box stay in sync, an invalid hex is refused with a message, and the colour is kept when switching modes and back;
  - a stage whose schema declares none of this renders and saves as before.
  The production settings modal gets one test confirming it renders the same preset and fit controls.
- No separate unit tests for the schema-field parser or the icon component. Editor tests reach them through behaviour.

## Out of Scope

- A 4K preset, or letting users save their own presets.
- Changing Blur's strength or style.
- A background other than a solid colour for Fit (gradient, image, extracted colour).
- Per-clip fit overrides. The setting applies to every clip in the stage.
- A live preview of the result on a real clip. The icons are illustrative.
- Changes to other stages, though the preset and option hints are written so other stages can use them later.
- Migrating saved pipelines. None is needed.

## Further Notes

- Today's Blur works as follows: a background copy is scaled up to cover the frame, cropped and blurred, and the foreground is scaled down to fit inside the frame, kept in shape, and centred over it. Blur and the new Fit differ only in what sits behind the clip.
- Frame sizes must stay even numbers, as they do now, because of the video format.
