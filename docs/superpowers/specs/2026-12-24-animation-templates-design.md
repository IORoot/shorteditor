# Animation templates: design overlays on a timeline and lay them over finished videos

Date: 2026-12-24
Status: ready-for-agent

Settled in grill-me rounds 1 to 3. It replaces the Templates part of the series redesign, which was dropped. **Build step 1 is a gate: it must pass before the rest starts** (see Further Notes).

## Problem Statement

The user wants titles, logos, end cards and animated graphics on their finished videos. Today the only way is to write an FFmpeg command by hand in a pipeline step. There is no way to see the result while designing it, reuse a design across pipelines, animate anything, or make one design fit videos of different lengths.

The user has a layer and timeline editor in their Postiz app, but it edits one known video, shows each layer as a still picture with no fades or movement, and is not connected to this app's pipelines.

## Solution

A new **Templates** tab, where the user designs animated overlays on a canvas with a timeline along the bottom. Layers can be text, shapes, SVGs, images, drawings and silent videos. They can be moved, transformed, styled with CSS values, aligned to a grid and animated in and out. Every value can also be typed in a panel, as in Figma or Photoshop.

A new **Template** stage in a pipeline lays one or more templates over each video. The user places them along a timeline as long as the final video. Any one video can have different placements or text.

Words used in this spec:

- **Template**: a saved overlay design with one shape, a length and a stack of layers.
- **Layer**: one item in a template, with its own look, position, timing and animations.
- **Placement**: one use of a template on a video: which template, when it starts, and which parts get it.
- **Asset**: an uploaded image, SVG, video or font, shared by all templates.
- **Overlay clip**: the transparent video made from the placements, which FFmpeg lays over the card's video.

## User Stories

### Templates tab

1. As an editor, I want a Templates tab, so that all my overlay designs are in one place.
2. As an editor, I want templates shown as named picture tiles that play on hover, so that I can find one by how it looks.
3. As an editor, I want a click on a tile to open its editor, so that changing a template takes one step.
4. As an editor, I want to create, rename, duplicate and delete templates, so that I can keep the library tidy.
5. As an editor, I want to duplicate a template to another shape, so that I can reuse a 9:16 design on square videos.
6. As an editor, I want deleting refused while a pipeline or card uses the template, with those named, so that I never break a pipeline by accident.
7. As a first-time user, I want four editable starters (title, lower third, corner logo, end card), so that I do not start from nothing.

### Canvas

8. As an editor, I want to choose a template's shape (9:16, 4:5, 1:1 or 16:9), so that it matches my videos.
9. As an editor, I want to add text, shapes, SVGs, images, freehand drawings and silent video clips, so that I can build any overlay.
10. As an editor, I want to drag layers around the canvas and resize them from handles, so that layout is direct.
11. As an editor, I want to rotate, tilt, skew, scale and flip a layer, so that I can give it any angle.
12. As an editor, I want to crop a layer by dragging or by typing, so that I can show only part of it.
13. As an editor, I want to recolour text, shapes and each colour inside an SVG, so that everything matches my brand.
14. As an editor, I want to invert a layer's colours, so that a dark logo works on a dark video.
15. As an editor, I want to zoom in and out, fit the frame, go to 100% and pan, so that I can do fine work.
16. As an editor, I want layers to sit partly or wholly outside the frame, so that they can slide in from off screen.
17. As an editor, I want to edit text in place with a double-click, so that I see it as I type.
18. As an editor, I want to select several layers and move, copy, paste, duplicate or delete them together, so that I can work faster.
19. As an editor, I want to nudge layers with the arrow keys, by 1 pixel or by 10 with Shift, so that I can place them exactly.
20. As an editor, I want to align and distribute layers to each other or to the frame, so that spacing is even.
21. As an editor, I want one of my finished videos behind the layers, or a plain colour or checkerboard, so that I can judge the overlay in context.

### Grid

22. As an editor, I want to show or hide a grid over the canvas, so that I can line things up.
23. As an editor, I want to set the grid's columns and rows by size or count, and its margin, offset, colour and opacity, so that it suits each design.
24. As an editor, I want snap to grid as its own switch, so that I can see the grid without snapping to it.
25. As an editor, I want layers to snap to each other, the frame edges and the centre, so that alignment needs no grid.
26. As an editor, I want to hold Cmd/Ctrl to turn snapping off for one drag, so that I can place something freely.
27. As an editor, I want the grid saved with the template and never rendered, so that it is there next time but never in a video.

### Values panel

28. As an editor, I want a panel listing every value of the selected layer, so that I can see exactly how it is set.
29. As an editor, I want to type any value I can drag, so that I can be precise.
30. As an editor, I want to set a layer's background, padding, border and corner radius, with separate sides and corners, so that I can make boxes and badges.
31. As an editor, I want solid colours, gradients, shadows, opacity and filters such as blur and brightness, so that I can style layers without another tool.
32. As an editor, I want full text settings (font, size, weight, italic, line height, letter spacing, alignment, case, colour, outline), so that type looks right.
33. As an editor, I want to add extra CSS for anything the panel does not list, so that I am never blocked by the panel.
34. As an editor, I want several selected layers to show "Mixed" where values differ, and one typed value to set them all, so that I can restyle in bulk.

### Timeline and animation

35. As an editor, I want one timeline row per layer, with the top row in front, so that order and timing are in one place.
36. As an editor, I want to drag a layer's bar to move it and its edges to change its start and end, so that timing is direct.
37. As an editor, I want to drag rows up and down, so that I can change which layer is in front.
38. As an editor, I want to hide, lock, rename and duplicate a layer from its row, so that busy templates stay manageable.
39. As an editor, I want to pin a layer to the start, the end, the whole length or a specific time, so that it lands correctly on videos of any length.
40. As an editor, I want a template to have a fixed length or fill to the end of the video, so that titles are short and logos stay on.
41. As an editor, I want to change the sample length of a "fill" template, so that I can see how its layers adapt.
42. As an editor, I want separate in and out animations (fade, slide, scale, wipe, blur), so that layers arrive and leave smoothly.
43. As an editor, I want to set each animation's length and curve, including a custom curve, so that movement feels right.
44. As an editor, I want to play, pause, step by frame and zoom the timeline, so that I can check the timing closely.
45. As an editor, I want bars to snap to the playhead, other layers and the ends, so that timings line up.
46. As an editor, I want an overlay video longer than its clip to loop, hold its last frame or disappear, so that I choose what happens.

### History and saving

47. As an editor, I want undo and redo, so that I can experiment safely.
48. As an editor, I want a panel naming each change, where I can click any entry to jump to it, so that I can go back several steps at once.
49. As an editor, I want one drag to count as one change, so that undo does what I expect.
50. As an editor, I want a Save button and a warning when I leave with unsaved changes, so that a half-finished edit never reaches a render.
51. As an editor, I want the last 20 saved versions kept and restorable, so that I can recover an older design.
52. As an editor, I want a Test render that plays a short clip made the real way, so that I can check a template before using it, without creating a batch or card.

### Assets and fonts

53. As an editor, I want one library of uploaded images, SVGs, videos and fonts shared by all templates, so that I upload my logo once.
54. As an editor, I want an asset in use to be protected from deletion, so that templates never lose a part.
55. As an editor, I want transparent videos to keep their transparency, so that I can use ready-made motion graphics.
56. As an editor, I want the same font list as Postiz plus my own uploads, so that I can match my brand.
57. As an editor, I want chosen fonts stored by the app, so that a render never depends on Google.
58. As an editor, I want Settings to tell me that assets are not in the export backup, so that I know to back up the data folder too.

### Template stage in a pipeline

59. As an editor, I want a Template stage between Join and Render, so that overlays count towards the file size limit.
60. As an editor, I want to place several templates on one video, each with its own start time, so that I can have a title, a logo and an end card.
61. As an editor, I want to drag placements along a timeline as long as the final video, so that I see where each one falls.
62. As an editor, I want to pick a finished video or type a length for that timeline in a pipeline, so that I can plan before any card has run.
63. As an editor, I want a placement to start from the start of the video or back from its end, so that end cards always land at the end.
64. As an editor, I want overlapping placements allowed, with the list order deciding which is in front, so that a logo can stay over a title.
65. As an editor, I want to switch a placement off without removing it, so that I can try a video without it.
66. As an editor, I want to choose whether a placement goes on all parts of a split video, only the first, or part 2 onwards, so that each part gets the right overlay.
67. As an editor, I want text to fill itself in from the caption tags and from part numbers, so that every video gets the right name and date.
68. As an editor, I want my existing pipelines unchanged until I add the stage, so that nothing changes by surprise.

### One video

69. As an editor, I want to add, remove, reorder, move or switch off placements on one card, so that I can treat one video differently.
70. As an editor, I want to change the text of a placement on one card, so that I can fix a name on one video.
71. As an editor, I want "Reset to pipeline" on a card, so that I can undo those changes.
72. As an editor, I want to run a card from the Template stage, so that a text fix does not repeat the earlier stages.
73. As an editor, I want finished videos left alone when I edit a template, so that nothing I have posted changes.
74. As an editor, I want an affected card to say "template changed since the last run", so that I know which videos are out of date.

### When something is wrong

75. As an editor, I want a card to stop with a clear reason when an overlay cannot be drawn, so that a video is never posted without it.
76. As an editor, I want the reason to name both shapes when a template's shape does not match, so that I know what to change.
77. As an editor, I want a layer that runs past the end cut off, and one that would never appear noted in the log, so that short videos still work.
78. As an editor, I want an empty tag to leave blank text and a note in the log, so that a missing date does not stop the video.
79. As an editor, I want Stop to end a template render promptly, so that I stay in control of the queue.
80. As an editor, I want templates to work for cards on the NAS and on my Mac worker with nothing new installed on the worker, so that Run on keeps working as it does now.

## Implementation Decisions

### Drawing and rendering

- **Layers are real HTML and CSS, and one drawing module draws them everywhere**: the editor, the tiles, the placement timeline and the render. This is what makes the preview match the video.
- **A hidden Chromium renders on the computer running the app**, never on a worker. It opens a page from the web app's own build. The page is told which time to show; nothing plays in real time, so the same input always gives the same frames.
- Transparent frames are captured at the video's size and frame rate. A stretch where nothing changes is captured once and repeated.
- FFmpeg extracts the frames of video layers beforehand, so the browser never decodes or seeks them.
- The frames become one overlay clip with transparency. For a card on an SSH worker it is sent to that card's scratch or work folder through the existing worker file transfer.
- The card's worker lays the overlay clip over the joined video in one FFmpeg pass at near-lossless quality and copies the sound. Render then encodes to the size limit as today.
- The hidden browser may load only this app's own addresses and renders one card at a time. Stopping a card stops it.
- **Postiz code reused:** timeline, panels, shapes, SVG cleaning and colour editing, restyled for this app. Its canvas drawing is not reused, because backgrounds, padding, borders and tilt are what CSS already does.

### Modules

- **Templates** (server, new): the library, saved versions, assets, fonts and the hidden browser. It imports only itself and shared code.
- **Template stage** (server, new built-in stage): video in, video out. It reaches templates only through a shared contract given to it by the stage context, as the architecture tests require.
- **Drawing module and placement timeline** (web, shared): used by the Templates area, the pipeline editor and the card page.
- **Templates area** (web, new): the tile grid and the editor. Desktop only, using the app's existing controls and light and dark themes.

### What is stored

- **Template:** name, shape, length (fixed seconds or fill to the end), grid settings and ordered layers. Saving makes a new version; the newest 20 are kept. Restoring makes a new version.
- **Layer:** kind, content, name, hidden, locked, look, position, timing pin, start, end, and a list of animations by property and time. In and out animations are stored in that list, so keyframes can be added later without changing saved templates.
- **Asset:** name, kind, file and size. Files live in the data folder. An asset used by any kept version cannot be deleted.
- **Template stage setting:** an ordered list of placements (template, start, counted from the start or the end, parts, on or off, text changes by layer) and an optional folder regex for tags. A card's own list is stored with its other stage settings.
- Each run records the version of every template it used. That record is what decides "template changed since the last run".
- New tables that hold paths must be covered by the check that protects path rewriting when a batch moves.

### Layer values

| Group | Values |
|---|---|
| Position and size | X, Y, width, height, lock proportions, anchor point |
| Transform | rotate, tilt X and Y with perspective, skew X and Y, scale, flip horizontal and vertical |
| Crop | top, right, bottom, left |
| Fill | solid colour, linear or radial gradient, image; opacity |
| Box | background, padding per side, border per side (width, style, colour), radius per corner |
| Text | font, size, weight, italic, line height, letter spacing, alignment, case, colour, outline |
| Effects | shadows (several), blur, brightness, contrast, saturation, hue, greyscale, invert, blend mode |
| Timing | pin, start, end, in and out animation with length and curve |
| Other CSS | extra declarations for anything not listed |

- Other CSS accepts declarations only. It refuses `url()`, `@` rules, and CSS animations and transitions, which would not follow the timeline.
- Blend modes mix a layer with the layers beneath it, not with the video.
- Slide has four directions. Curves are linear, ease in, ease out, ease in-out, overshoot and custom.

### Shapes and lengths

- Templates are designed at 1080×1920, 1080×1350, 1080×1080 or 1920×1080 and scale to a video of the same shape at another size.
- Duplicating to another shape keeps each layer's distance from its nearest edges; the user then adjusts it.
- Layer timing is inside the template's own length. A placement's start is on the video's timeline.
- On a card the placement timeline is that video's real length. A pipeline has no single final length, so it uses a chosen finished video or a typed length; placements counted from the end stay with the end.

### Uploads and fonts

- Images: PNG, JPEG, WebP. Video: MP4, MOV, WebM. Fonts: TTF, OTF, WOFF2. SVGs have scripts, event handlers and outside links removed.
- Videos the browser cannot play get a playable copy that keeps transparency.
- A chosen Google font is downloaded once into the data folder.

### Edge cases

| Case | Result |
|---|---|
| A layer or placement runs past the end | cut off at the end |
| It would never appear | skipped, with a line in the log |
| A tag has no value | blank text, with a line in the log |
| An unknown tag | card stops, naming the tag |
| The template's shape differs from the video's | card stops, naming both shapes |
| An asset, font or template is missing | card stops, naming it |
| The browser fails or times out | card stops with the reason; Run from here can retry |
| No placements apply | the video passes through unchanged, not re-encoded |

### New dependencies

- Chromium in the Docker image, and Playwright for Python to drive it. A developer's own computer needs Chromium too. The Chromium image used for testing was 586 MB.

## Testing Decisions

A good test here checks what the user would see: pixels in the finished video, or what the app answers. It does not check which functions were called or how the browser was driven.

**The main seam is the Template stage, run as the pipeline runs it**, with a real browser and real FFmpeg on small generated videos. This was agreed with the user. It reads pixels inside and outside each layer before, during and after its timing, and covers:

- every shape, and start, end, whole-length and specific-time pins;
- fixed-length and fill-to-the-end templates;
- overlapping placements, and parts of a split video;
- text tags and per-card text;
- every row of the edge case table;
- Test render, which uses the same route.

Two smaller seams cover what the stage cannot see:

- **The app's HTTP interface**, for the library, versions, assets, refused deletes, SVG cleaning and Other CSS refusals.
- **The editor screens**, for canvas and panel staying in step, snapping, history, and dragging on both timelines.

A **match check** draws each layer kind and value group in the editor's page and compares it with the rendered frame at the same time.

**Prior art:** the join-fit tests run real FFmpeg on generated clips and read the result; the card stage settings tests cover per-card changes through both the service and HTTP; the web component tests cover the render timeline and stage settings. Slow browser and FFmpeg tests use the existing `full` marker, with one quick render in the normal run.

**Not proved by tests:** that animations look good, and real render times on the NAS. The user judges the first by eye. The second is timed with a real video.

## Out of Scope

- Keyframes, beyond leaving room for them in the saved format.
- Music, sound effects and sound from overlay videos.
- Effects that change the video underneath, including blend modes and background blur against the video.
- Grouping layers, and splitting a layer in two.
- Editing templates on a phone.
- Templates that adapt to a different shape by themselves.
- Adding assets and fonts to the app's backups.
- Rendering overlays on a worker.
- Autosave.

## Further Notes

### Build order

1. **Prove the route (gate).** One hard-coded text layer with a border, tilt and fade goes through hidden Chromium, an overlay clip and FFmpeg, on the NAS and with the Mac as worker. Choose the transparent format here, trying QuickTime Animation first. Measure time and memory. It passes if 60 seconds of non-stop animation takes at most 4 minutes on the NAS while the app stays usable. If it fails, stop and review the approach with the user.
2. Template library, versions, assets and fonts on the server. Add the five words above to the glossary.
3. Drawing module, Template stage, tags and edge cases, with the main and match checks.
4. Editor: canvas, layers, values panel, grid and snapping.
5. Editor: timeline, animations, history, saved versions and Test render.
6. Templates tab with starters.
7. Placement timeline in the pipeline and on cards, with changes for one video. This is the first step where the user can put a template on a real video.

### Measurements on 2026-12-24, at 1080×1920

| Test | Mac | NAS |
|---|---|---|
| Full-frame CSS capture | 80 ms a frame | not measured |
| The same with 4 pages at once | 27 ms a frame | not measured |
| Canvas drawing to PNG, for comparison | 9 ms a frame | 20 ms a frame |
| FFmpeg 5-second test encode, without and with an overlay | not measured | 2.8 s and 3.3 s |

The NAS took about twice as long as the Mac on the canvas test. If CSS capture follows that, a minute of non-stop animation at 30 fps would take roughly two minutes there. This is an estimate, which is why step 1 is a gate.

### Known risk in existing code

"Template changed since the last run" relies on the existing check for changed stage settings. The 2026-12-24 architecture review found that check misses some changes and can take about 11 seconds of CPU on a stage with many default settings. Fix it before step 7.
