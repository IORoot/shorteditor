# Series redesign: one place for Gather, Make and Post, plus the template editor

Status: ready-for-agent

Design: the Doop prototype "Studio – one design" (56 screens) on the self-hosted Doop canvas. It is the visual reference for every screen named here.

## Problem Statement

To get from clips on disk to a post in Postiz, the user has to set up three separate things in three separate tabs:

- a collector, which sorts the clips into folders;
- a pipeline, which says how a video is made;
- a batch, which watches the folders and runs the pipeline on each one.

They only work as a set: in practice every collector has exactly one batch, and every batch one pipeline. Nothing shows them together, so the user cannot see at a glance what a "Saturday Class" setup does, whether it is healthy, or what needs their attention. Words like "card", "pass", "batch" and "watch" describe how the app works inside, not what the user is doing.

The user also wants overlay graphics and text on the finished videos (a title, a date, a logo, an end card). Today that is only possible by hand with an FFmpeg command step.

Whatever the new design looks like, nothing that v1.0.0 can do may be lost.

## Solution

Each repeating setup becomes a **series**: one thing with three stages, always shown in the same bar at the top of its page.

- **Gather**: where clips come from and which ones belong together. A series either sorts loose clips into folders (today's collector) or uses folders as they are (today's batch from folders).
- **Make**: how a video is made. The series uses a pipeline from the library (linked), copies one as its own steps, or builds new steps.
- **Post**: where the finished video goes. This is a list of destinations: none, one or several. Postiz is the only destination type for now.

The app's main sections become:

- **Series**: the home page. It shows a "Needs you" list at the top, a grid of series, and a "Set up a series" strip with a **New series** button.
- **Output**: every video the series have made, with today's actions and views.
- **Pipelines**: the library of saved ways of making a video.
- **Templates**: a shared library of overlays, edited in a new template editor.
- **Settings**: Postiz and AI keys, as today.

A new **Template** step lays a template over the video before it is rendered.

What the user sees changes; what the app does underneath stays the same. The collectors, batches, cards and stages that run today keep running. A series is built on top of them, and the user's six existing setups become six series automatically when the new version first starts.

## User Stories

### Finding your way

1. As the editor, I want the app to open on my list of series, so that I see everything that makes videos in one place.
2. As the editor, I want a "Needs you" list at the top of the Series page, so that I see straight away every video waiting for me, every failed video and every offline source.
3. As the editor, I want each "Needs you" item to have one button that takes me to the fix, so that dealing with it takes one click.
4. As the editor, I want each series card to show its On switch, shape, health and a one-line summary of Gather, Make and Post, so that I can tell what each series does without opening it.
5. As the editor, I want a "Set up a series" strip and a New series button under the grid, so that starting a new series is always easy to find.
6. As a first-time user, I want an empty Series page that explains the three stages and tells me to connect Postiz and an AI key first, so that I know how to start.
7. As the editor, I want the sidebar to show how many videos need me next to Output, so that I notice them from any page.
8. As the editor, I want the sidebar to show whether the backend is online, as today, so that I know when the app cannot work.

### A series page

9. As the editor, I want every series page to show the same Gather, Make and Post bar with a short summary in each part, so that every series reads the same way.
10. As the editor, I want to click a stage in the bar to see and edit all of its settings, and click it again to close it, so that editing is one step away.
11. As the editor, I want the series page to show its latest videos and its run history when no stage is open, so that I can see what it has been doing.
12. As the editor, I want the run history to show each run's time, what started it (watched, scheduled or by hand), its outcome (done, caught up, skipped, failed) and what it did, so that I can trust or debug the gathering.
13. As the editor, I want to undo a run that moved files, as today, so that a wrong move can be put back.
14. As the editor, I want one On switch per series, so that I can stop or start everything the series does at once.
15. As the editor, I want **Check now** and **Gather now** on the series page, so that I can make it look for new clips and folders, or gather straight away.
16. As the editor, I want **Gather now** to show the plan first (what would be moved, left in place and made), with a dry run that changes nothing, so that I never move files by surprise.
17. As the editor, I want a "⋯" menu on each series card and page with Pause, Resume, Stop, Remake all videos, Check now, Rename, Duplicate and Delete, so that every series-wide action is in one place.
18. As the editor, I want Pause, Resume, Stop and Remake all videos on a series to act on all of its videos, as today's batch actions do, so that I can control a whole series at once.
19. As the editor, I want **Remake all videos** to ask first, saying how many videos will be remade and how many queued Postiz posts will be replaced, so that I never replace posts by accident.
20. As the editor, I want Duplicate to open a new series filled in from this one, switched off, with nothing saved until I give it a folder name no other series uses, so that I can make a similar series quickly without two series making the same videos.
21. As the editor, I want deleting a series to keep its videos and files, and to let me undo it from the notice that follows, so that a mistake costs nothing.
22. As the editor, I want an unticked "Also delete its output folders from disk" box when deleting, which says that part cannot be undone, so that removing files is always a separate, deliberate choice.

### Gather: sorting loose clips

23. As the editor, I want to choose between "Sort loose clips" and "Use folders as they are", so that one series type covers both of today's ways of getting clips.
24. As the editor, I want to choose a source on this computer or on an SSH host (host, user, key path), so that I can gather from the NAS as today.
25. As the editor, I want to browse for a folder in a folder picker, so that I do not have to type paths.
26. As the editor, I want to collect when clips arrive (check every N seconds, wait until the folder is still for N seconds, most files per run), on a schedule (daily, weekly with days, monthly, or cron, at a time), or by hand, so that I keep every timing option of today.
27. As the editor, I want to see when the next scheduled run is, and know that a missed run happens once the backend returns, so that I trust the schedule.
28. As the editor, I want filter groups, where a clip is kept if it matches any group and a group matches if all its rules do, so that I keep today's filter logic.
29. As the editor, I want each rule to include or exclude, and to be one of: name contains, glob, regex, date range, weekday, time window or random pick, so that every rule type of today is available.
30. As the editor, I want text rules to have a match-case switch, and date rules to read the date from the modified time, the created time or the clip's name (with a pattern such as GX_YYYYMMDD), so that rules work on my camera's files.
31. As the editor, I want a random pick by count or percentage, over all clips or each folder, with a seed where 0 means a new sample each run, so that random series work as today.
32. As the editor, I want to group clips by none, day, week or month, choose move, copy or link, set where the folders go, and build the folder name from tokens I can insert, so that I keep today's output options.
33. As the editor, I want a live preview listing every file in the source with whether it is collected and the folder it would go to, which I can refresh, so that I see the effect of my rules before saving.
34. As the editor, I want the folder-name preview to show the number a repeated name gets (for example youth-random-5), so that I can predict folder names exactly.
35. As the editor, I want every folder my series' collector makes to become a video as soon as the collector has finished with it, so that I do not wait for the folder to settle.
36. As the editor, I want a folder I make by hand in the shared folder, named the way my series names its folders, to become a video of that series too, so that I can add a session by hand as today.
37. As the editor, I want saving a series to be refused when its folder names would also match another series, with the other series named, so that no folder is ever made into two videos.
38. As the editor, I want each run's details to list the files it left in place, a running run to show it is running, and auto-collect to say how many matching files are waiting, so that I keep today's run details.

### Gather: using folders as they are

39. As the editor, I want to point a series at a parent folder and a folder name pattern (with presets such as "Date first" or "Any folder", or my own regular expression), so that each matching subfolder becomes one video.
40. As the editor, I want "Ignore subfolders" to make the parent folder itself one video, as today, so that I keep that option.
41. As the editor, I want a preview of the folders found, each marked will create, already batched, already there, no videos, or cannot be fully read, so that I know what will happen.
42. As the editor, I want "Keep watching this folder" with check every, unchanged for and most per check, so that new folders become videos by themselves.
43. As the editor, I want to choose whether the folders already there are made into videos now, so that switching watching on does not flood me with old videos.
44. As the editor, I want to see folders that are still settling and to process one now, so that I do not have to wait.

### Making the videos

45. As the editor, I want to choose whether a series starts its videos automatically or waits for me to start them, so that I keep today's auto run.
46. As the editor, I want videos waiting to be started shown as "Waiting for you to start" with a **Start** button, on their page and as an action in Output, so that starting by hand is easy.
47. As the editor, I want to choose which worker a series runs on, so that I keep today's Run on setting.
48. As the editor, I want to set the output folder and the folder name for each video, with today's rules on when they can change, so that files land where I expect.

### Make: the pipeline library

49. As the editor, I want the Make stage to start with my library of pipelines, showing each one's steps and which series use it, so that I reuse what I have already built.
50. As the editor, I want to **use** a library pipeline, so that the series stays linked and later improvements to the pipeline reach it.
51. As the editor, I want to **copy** a library pipeline for this series, so that I can change the steps without touching anything else.
52. As the editor, I want to **build a new one** from empty steps, with the option to save it to the library under a name, so that a new way of working can be reused later.
53. As the editor, I want the Make stage to show whether the series is linked to a pipeline or has its own copy, with Change pipeline and Copy for this series buttons, so that I always know what an edit will affect.
54. As the editor, I want saving a change to a linked pipeline that other series use to ask "Change all N series" or "Copy for this series", so that I never change another series by accident.
55. As the editor, I want to save a series' own steps to the library later, so that a copy that works well can be shared.
56. As the editor, I want to see each step's settings when I click it, reorder steps by dragging, switch steps on and off, remove them, and add steps from a library that only offers steps that fit at that point, so that I keep today's pipeline editor.
57. As the editor, I want my own stage files from the stages folder to appear in the add-step library, so that custom steps keep working.
58. As the editor, I want the order checked as I edit, with Save off while the order has a problem, so that I cannot save a broken pipeline.
59. As the editor, I want every setting of every step available, including Detect action's model, prompt, variables, frames per second, three retry prompts, padding, join and drop lengths and cut point mode, Review by hand, Apply my trims and FFmpeg command, so that nothing from today is lost.

### Pipelines page

60. As the editor, I want a Pipelines page in the sidebar listing each pipeline's on switch, name, description, steps, used by, max length, max size and last update, so that I can manage the library.
61. As the editor, I want to create, edit, rename, describe, duplicate and delete pipelines there, so that the library is easy to keep tidy.
62. As the editor, I want switching off a pipeline that series use to tell me how many series stop and that a running video finishes, and to let me keep it on, so that I do not stop series by accident.
63. As the editor, I want the pipeline editor to show the series that use it and the videos it made recently, so that I know the effect of a change.
64. As the editor, I want deleting a pipeline that any series uses to be refused, with a suggestion to switch it off instead, so that no series loses its steps.
65. As the editor, I want a new pipeline to start from the standard steps, and a new install to come with one working pipeline, so that I never start from nothing.
66. As the editor, I want a series whose linked pipeline is switched off to show as "Pipeline off" in Needs you, with buttons to switch the pipeline back on or pick another, so that a series never stops silently.

### Post: destinations

67. As the editor, I want a series to have no destination, one or several, so that I can just keep the file, or post it to more than one place.
68. As the editor, I want the finished file always kept in the output folder whatever the destinations, so that I always have the video.
69. As the editor, I want to add a destination by choosing its type, with Postiz the only type for now, so that new types can be added later in the same place.
70. As the editor, I want a Postiz destination to keep every setting of today: upload and queue or upload only, schedule or draft, Postiz pipeline, media folder, channels with their own options (Instagram post or story, collaborators, trial reel; YouTube title and visibility), caption with tags, the folder regex that makes tags, and approval (post automatically or ask me first), so that posting works exactly as today.
71. As the editor, I want the caption to show a preview with the tags filled in, so that I see what will be posted.
72. As the editor, I want each destination of a video to keep its own caption edit, its own Postiz record and its own replace, so that two Postiz destinations never overwrite each other.

### Output

73. As the editor, I want an Output page listing every video from every series, newest first, so that I have one place for results.
74. As the editor, I want to filter Output by All, Needs you, Making and In Postiz, by series, and by searching folder names, so that I find a video quickly.
75. As the editor, I want List, Grid and Board views of Output, remembered between visits, so that I keep today's three views.
76. As the editor, I want to choose videos (one by one, Select all, Select none) and Pause, Resume, Stop, Run again, Clear output or Delete them together, so that I keep today's bulk actions.
77. As the editor, I want a bulk action to report how many were done and why each of the rest was not, so that I know what happened.
78. As the editor, I want deleting videos to ask first and say their output folders are deleted too and this cannot be undone, as today, so that I do not lose files by accident.
79. As the editor, I want folders that are waiting to settle shown in Output with Process now, so that I can see and start them.
80. As the editor, I want a video that has gone to Postiz shown as "In Postiz", so that its state reflects what the app knows.
81. As the editor, I want to act on the videos of several series at once by filtering Output and choosing Select all, so that I do not need to choose several series on the Series page.

### One video

82. As the editor, I want a video's page to show the player, its steps, its clips, its logs (pipeline and FFmpeg, by pass) and where it went, so that everything about the video is on one page.
83. As the editor, I want to click a step to change its settings for this video only, see which settings differ from the pipeline, reset one or all, and run from that step, so that I keep today's per-card stage settings.
84. As the editor, I want to be told when the pipeline changed since this video was made, so that I know what a re-run would use.
85. As the editor, I want each step's details (clips found, encodes, frame rate, length, picture size, file size, whether it was re-rendered to fit), so that I keep today's stage details.
86. As the editor, I want to see each clip's AI cut-point versions, choose another version, or send one clip or every clip to the AI again, so that I keep today's cut versions.
87. As the editor, I want to download the video, see its size and format, and copy its Postiz media ID, so that I keep today's output details.
88. As the editor, I want Run again, Stop and Delete on a video, so that I can control it.
89. As the editor, I want a video that failed to show the step it failed at, the reason and the logs, with Clear output and Run again, so that I can fix and retry it.
90. As the editor, I want a video waiting for approval to let me edit its caption for this video only and then approve and post it, so that I keep manual approval.
91. As the editor, I want a video stopped at Review by hand to let me tick the clips to keep, so that I keep that step.
92. As the editor, I want a video over its length limit to offer "Drop the shortest clips", "Keep the first clips" and "Let me pick", with the new length shown for each, and a link to change the limit for the series, so that I can fix it the way I want.

### Trimming and reposting

93. As the editor, I want **Trim clips** on a video, and clicking a clip row, to open the trim screen, so that I can change its cuts.
94. As the editor, I want the trim screen to list every clip with "AI cut", "Your cut" or "Not used", show the selected clip's parts with in and out points I can type or nudge by a tenth of a second, and add, remove or reset parts, so that I keep today's trim editing.
95. As the editor, I want to reset a whole clip to the AI cut, so that I can undo my trims.
96. As the editor, I want a render timeline with every clip at its true length, where I drag the edges of the kept parts or slide a part, zoom in and out, and click to move the playhead, so that I keep today's timeline.
97. As the editor, I want the preview to show the point I am changing, and switch back to the finished video, so that I see exactly where I am cutting.
98. As the editor, I want Cmd/Ctrl+Z and Shift+Cmd/Ctrl+Z to step back and forward through my cut edits, with one drag counting as one step, so that I keep today's undo while trimming.
99. As the editor, I want Save (without re-rendering) and "Save, re-render and repost", so that I choose when the video is made again.
100. As the editor, I want reposting to ask "Replace the video in Postiz?" with the number of channels, and to say posts already out are not changed, so that I know what will happen.
101. As the editor, I want to see every earlier cut of a video and roll back to any one that can be restored, so that I keep today's cut history.
102. As the editor, I want trimming locked while the video is running, and to be told when its steps have no Apply my trims, so that I understand when I cannot trim.

### Templates

103. As the editor, I want a Templates page listing shared templates with a preview, so that I can reuse overlays across series.
104. As the editor, I want a template editor where I add text, image, logo and colour-block layers and drag them on a video frame, so that I can design overlays without FFmpeg.
105. As the editor, I want each layer shown for the whole video, the first N seconds or the last N seconds, so that I can make titles and end cards.
106. As the editor, I want text layers to fill themselves from tags such as the series name, the date and the folder's caption tags, so that every video gets the right text automatically.
107. As the editor, I want layers pinned to an edge or corner, so that one template works on 9:16 and 1:1 videos.
108. As the editor, I want to reorder, hide and delete layers, and set font size, colour and box colour, so that I control the look.
109. As the editor, I want to upload images and logos for layers, so that I can use my brand.
110. As the editor, I want to preview a template on a sample frame of each shape, so that I can check it before using it.
111. As the editor, I want a Template step in Make that picks a template (or none) and shows which other series use it, so that I can apply overlays to a series.
112. As the editor, I want to change a template's text for one video only, so that I can correct a single video.
113. As the editor, I want **Run from Template** on a video, so that a text change re-makes only what it needs to.

### Settings, phone and existing data

114. As the editor, I want every series, video, pipeline and template page to have its own address that works with back and forward, and links to videos from the old version to still open the right video, so that I can bookmark and share pages.
115. As the editor, I want Settings to keep the Postiz address, local address, key, test connection and remove key, and the AI key and model with save and remove, so that nothing is lost.
116. As the editor, I want the Series page, Output and approving a video to work on my phone, so that I can deal with "Needs you" away from my desk.
117. As the editor, I want my six existing setups to appear as six series with their history, videos, Postiz links, trims and cut versions, so that upgrading costs me nothing.
118. As the editor, I want a collector or batch that has no partner to become a series that is switched off, so that nothing is lost and nothing starts by surprise.
119. As the editor, I want a copy of my database kept before the upgrade, so that I can go back if something goes wrong.

## Implementation Decisions

### Domain model

- **Series** is a new record that owns a repeating setup. It does not replace the existing records; it composes them:
  - a gather mode, either *sort* or *folders*;
  - in *sort* mode, a reference to the collector that sorts loose clips into folders;
  - a reference to the watching batch that turns folders into cards;
  - its Make choice: either a linked library pipeline, or its own steps (kept as the batch's own steps, which batches made before pipelines already support);
  - its destinations;
  - its On state, name, shape label and a soft-deleted marker.
  
  The collector, scheduler, watch, batch, card, run and stage code keep doing the work, so behaviour, settings and their validation rules are unchanged.
- **Which folders become a series' videos.** Many series share one drop folder: today all six collectors read from and write their new folders into the same `__process__` folder, side by side, and each batch picks its own folders by name pattern. A series takes two kinds of folder, and there is no separate mode for either:
  - **Folders its collector made.** When a collector run finishes, it hands the series the folders it moved, copied or linked into (the move records already list them). Each becomes a card straight away, without the settle wait, because the run is known to be finished.
  - **Folders made by hand.** The watch still scans the shared folder for folders whose names match a pattern. In *sort* mode the pattern is worked out from the series' folder name template (with its tokens and numbering suffix), so there is no pattern field to keep in step. In *folders* mode the user sets the pattern, as today. These folders still wait to settle.
  
  The watch's list of folders already handled stays, so no folder becomes two videos of one series.
- **No two series may take the same folder.** Saving a series is refused when its folder names or pattern could match another series' folders, and the response names that series. A duplicated series starts switched off with no folder name, and cannot be saved until it has one that does not overlap.
- **Card** stays the internal term and API name. The interface calls a card a **video**, and a batch is never shown. Pass, run and card numbers appear only in logs and details.
- **The series' On switch** sets, together: the collector active, its schedule enabled or auto-collect on, and the batch's watching. Turning it off pauses nothing that is already running.
- **Start videos (automatically or by hand)** is the batch's auto run.
- **Pipelines in the library cover Make only.** Export stages are no longer allowed in a library pipeline or in a series' own steps; the order check refuses them.
- **Destinations** are an ordered list on the series. Each holds a type and that type's settings. The Postiz type's settings are exactly today's Post-iz stage settings. When a card is planned, the runner adds one export step per destination after the Make steps, so export stages, approval, replace and repost, export records and the Output tab's data work as today. A series with no destinations ends at Render.
- **Each destination is told apart by its own id, not by its stage key.** Today a card's per-stage settings (including a caption edited for one video) are stored by stage key, and export records by card. With several Postiz destinations these would collide. So a card's destination settings, its Postiz export records, and replace, repost and roll back are all keyed by card and destination id. Migrated records take the id of the series' one Postiz destination.
- **Linked or own steps:** a series has either a pipeline id (linked) or its own steps (copied or built). *Copy for this series* copies the pipeline's steps into the series. *Save to the library* creates a pipeline from the series' own steps and links the series to it. A card's per-video settings work as today.
- **Deleting a pipeline used by any series is refused**, with a suggestion to switch it off, as today. A new pipeline starts from the standard steps, and a new install gets one working pipeline, as today.
- **A series linked to a switched-off pipeline** makes no videos and shows "Pipeline off" in its health and in Needs you.
- **Remake all videos** is today's batch Run again. Before it runs, the server reports how many cards it would remake and how many queued Postiz posts it would replace, and it runs only when the request confirms, in the same way approving a card asks before replacing posts.
- **Removed:** two server features that have never had a button: reposting a card using only one of its source videos (the sources endpoint and the source option of rerun-from), and running a card or batch again on a different pipeline (the pipeline option of run card and run again). No card in the current data uses either. The trim-and-repost match stops comparing the source.
- **Saving a change to a linked pipeline used by more than one series** is refused unless the request says either *change all* or *copy for this series*. The response names the series that use it, so the client can ask.
- **Deleting a series** marks it deleted, switches it off, and hides it, with Undo restoring it, like today's collector delete. Its cards stay and still show in Output under the series' name. Only when "Also delete its output folders" is ticked are the output folders removed, at once and for good, using today's card delete.
- **"In Postiz"** is the interface's one state for a card with a successful export record. The app does not ask Postiz whether a post has gone out.
- **"Let me pick" for Limit length** is a new blocked choice on Limit length. It shows the clips with their lengths as Review by hand does, and resolving it with picks keeps those clips, then applies the limit. The live total in the screen is worked out by the client.
- **Folder search** in Output filters by the card's folder name.
- **Health of a series** for its card and "Needs you" comes from what exists today: a blocked or held-for-approval card, a failed card, the collector's status note (such as an unreachable source), the watch's last error, and the series being off ("Paused").

### Template feature

- **Template** is a new shared library record: a name and an ordered list of layers. Each layer has:
  - a kind (text, image, logo, colour block);
  - an anchor (one of nine edge, corner or centre points), an offset and a size, as fractions of the frame, so one template fits 9:16 and 1:1;
  - timing: the whole video, the first N seconds or the last N seconds;
  - style: font size, text colour, box colour, opacity;
  - its content: text with tags, or an uploaded image.
- **Template images** are uploaded to the server and stored beside the database, and are referenced by id.
- **Text tags** are the caption's tags: name, date, the series name, and the named parts of the folder regex. A card can override the text of each text layer for that video only, stored like other per-card stage settings.
- **The Template stage** is a new built-in stage. It takes the joined video and returns a video, and sits after Join in order and before Render. Its settings are the template id (or none) and the per-video text overrides. It is offered in the add-step library and in the order check.
- **Rendering a template:** the stage turns each layer into a transparent image at the video's frame size, then composites them over the video with FFmpeg's overlay filter, each shown only during its timing. The installed FFmpeg build has no text filter, so text is drawn by the server with a bundled font (a new imaging dependency) rather than by FFmpeg. To avoid a second full encode, this stage's work may be merged into Render's encode, as long as the per-video "Run from Template" start point and the stage's own log lines still exist.
- **The template editor** is a web screen with:
  - a layer list (reorder, hide, delete);
  - a frame of the chosen shape where layers are dragged and resized;
  - layer settings (kind, anchor, timing, style, content);
  - a shape switch for previews;
  - a sample preview that the server renders from the same layer images.
- **Templates are shared**, and the Template step shows which series use a template.

### API

- **A new series router** handles:
  - list, read, create, update, delete, undo delete and duplicate;
  - on and off;
  - check now, dry run and gather now, wrapping the collector's dry run and run, and the batch's check;
  - pause, resume, stop and remake all videos, wrapping today's batch actions, with remake needing a confirm;
  - the Make choice: use, copy, save to the library;
  - destinations.
  
  Create and update validate each part with today's rules (collector config, schedule, batch and watch settings, stage settings).
- **Library pipelines** keep their endpoints. "Used by" lists series instead of batches. Updating a pipeline takes an optional choice (*change all* or *copy for this series*) and refuses with the list of series when one is needed.
- **A new templates router** handles template list, read, create, update, delete, image upload and preview render.
- **Card, trim, cut-version, stage-setting, approve, resolve, repost, export, log, output, still and thumbnail endpoints are unchanged.** The card list adds the card's series id and name and the "In Postiz" flag.
- Collector, batch and watch endpoints stay available for the migration and for tests. The new web app does not use them directly.

### Migration

- On first start of the new version, before anything runs:
  1. Copy the database file beside itself.
  2. In one transaction, create one series per watching or folder batch. Pair it with the collector whose folders the batch takes. Output folders cannot decide this, because all six current collectors write into the same folder that all six batches watch. Instead, for each collector, make a sample folder name from its folder name template on a date its weekday and date filters allow, and pair it with the one batch whose folder pattern matches that name. (All six current setups pair this way.) A collector or batch that does not pair exactly one-to-one becomes a series that is switched off, with a Needs you item asking the user to check it.
  3. Link the series to the batch's pipeline.
  4. Move the Post-iz steps out of that pipeline into the series' destinations, with the same settings, ids and order.
- Collectors with no batch become *sort* series that are switched off. Batches made from one folder become *folders* series with "Ignore subfolders" on.
- If several series use the same pipeline, and their Post-iz settings differ, the pipeline is copied so each series keeps exactly what it had.
- The migration records that it ran and does nothing on later starts. Exports, cards, cut versions and trims keep their ids, so Postiz replace and repost keep working.

### Web app

- The navigation becomes Series, Output, Pipelines, Templates and Settings. Today's Collectors, Pipeline and Production tabs are removed, and their components are reused inside the new screens. That includes:
  - filter groups, the schedule panel, folder previews and the folder picker;
  - stage settings and the step list, the add-step library and the checks panel;
  - Postiz pickers;
  - trims, the render timeline and cut versions;
  - the repost panel and confirm dialogs;
  - board, grid and list views, the action bar and the outcome report.
- New top-level feature areas (series, output, templates) follow the existing rule that a feature imports only from itself and shared code.
- Every series, video, pipeline and template page has its own address that works with back and forward. Today's video addresses redirect to the new video page.
- The trim screen keeps today's undo and redo of cut edits.
- The Series page has no way to choose several series. Acting on many videos at once is done from Output.
- Shared code may hold the domain modules and types that its components use (for example the production, collection and pipeline lib modules). `shared/` still imports no stage, so the architecture test holds. Moving them is part of the shared-components ticket.
- The look follows the prototype: one light theme, one accent colour, a left sidebar, desktop first. The Series page, Output and a video waiting for approval also have phone layouts.

### Glossary

The glossary gains these terms:

- **Series**: the repeating setup the user sees.
- **Gather / Make / Post**: its three stages.
- **Destination**: where a finished video is sent.
- **Template** and **template layer**.
- **Linked pipeline / own steps**: how a series uses a pipeline.
- **In Postiz**: the state of a card sent to Postiz.

"Pipeline" grows to mean a library pipeline used by series. "Output (tab)" becomes the Output page.

## Testing Decisions

- **What makes a good test:** it drives the app from the outside, the way a user or the web app would, and checks what they would see: responses, files on disk, videos made, requests sent to Postiz. It does not check internal calls or table layouts.
- **Seam 1: the server's web API.** Tests drive the FastAPI app with the existing test client against a temporary database, with fakes for the clock, Postiz and the AI model as today. They cover:
  - creating, editing, switching off and on, duplicating, deleting and undoing a series in both gather modes, and that each part is validated with today's rules;
  - that a series' On switch, Check now, Gather now and dry run drive the collector and the watching batch, so the folders a run makes become cards at once, and a matching folder made by hand becomes a card once it settles;
  - that two series sharing one drop folder each get only their own folders, that a save whose folder names overlap another series is refused, and that a duplicate cannot be saved until its folder name is its own;
  - that Remake all videos is refused without a confirm, and the refusal gives the number of cards and queued posts;
  - that two Postiz destinations on one series keep separate captions, records and replaces;
  - that a pipeline used by a series cannot be deleted, and a switched-off linked pipeline shows "Pipeline off";
  - use, copy and save-to-library, and the *change all / copy for this series* refusal on a shared pipeline;
  - that export stages are refused in pipelines, that destinations become export steps (none, one or two), and that replace, repost and roll back still work through a destination;
  - delete with and without deleting output folders;
  - "Let me pick" on Limit length;
  - templates: create, edit, upload an image, and render. The Template stage runs real FFmpeg on a small generated clip, and the test checks frame pixels where a layer should and should not be, at 9:16 and 1:1, and inside and outside a layer's timing;
  - the migration: a copy of a v1.0.0 database (six collectors and six batches all sharing one folder, six pipelines, cards with trims, cut versions and export records) is upgraded. The test checks that each collector pairs with the right batch, the six series, their settings, unchanged card and export ids, that a repost on a migrated card finds its Postiz posts, and that a second start changes nothing.
  
  Prior art: the production API tests, the trims API and card stage-settings API tests, the collection API tests, and the pipeline API tests. The join-fit spec's helper for generating test clips is reused.
- **Seam 2: the whole web app against a fake server.** Tests render the app with a fake fetch that records requests, as in the existing Production integration tests. They cover:
  - navigation; the Series page with Needs you; the Gather, Make and Post bar on a series;
  - the Make chooser and the change-all dialog; the Pipelines page; destinations;
  - Output filters, views and bulk actions with the outcome report;
  - each state of a video (approve, pick clips, too long, failed);
  - the trim screen with undo and redo, and the repost confirm;
  - page addresses, back and forward, and old video links;
  - the Remake all videos confirm and the duplicate's folder-name rule;
  - the template editor;
  - phone layouts of the three phone screens.
  
  Existing component tests move with their components.
- **Parity check:** a test-plan table in the first implementation ticket lists every v1.0.0 control and behaviour found in the audit, each mapped to the test that covers it. A capability with no test is a bug in the plan.
- Slow tests (real FFmpeg, migration) are tagged `full`, as today.

## Out of Scope

- Destination types other than Postiz. The destination list is built so they can be added.
- Asking Postiz whether a post has gone out, or showing post times.
- Keyframes, animation or transitions in templates.
- Dark mode.
- A global pause of all work, remote SSH workers, or other changes to how and where work runs.
- Changes to how stages work, beyond moving export stages to destinations, adding the Template stage and adding "Let me pick".
- One-off videos outside a series. Making a video from folders that already exist stays possible through a *folders* series.

## Further Notes

- **The prototype's sample data is made up.** It shows one pipeline shared by two series to illustrate linking. Real data migrates one pipeline per series.
- **Not drawn in the prototype:** loading and error states, empty lists, and today's limits on editing. For example, the input folder, pipeline and worker can change only while no video is waiting or running, and the output folder only before any video is finished. All of these must be kept, with today's messages.
- **The spec wins where it differs from the prototype.** The prototype still shows "Run now" (now Gather now) and "Run again" in the series menu (now Remake all videos), and does not show the overlap check, "Pipeline off" or the Start button.
- **"Let me pick"** and the template editor are the only new behaviour. Everything else is a new arrangement of what v1.0.0 already does.
- **Rendering order:** the template must be applied before Render, so Render's size limit includes the overlay and the video is encoded once.
- **No ADRs exist yet.** Merging collector, batch and pipeline into the series, and moving exports out of pipelines, are worth recording as ADRs when built.
