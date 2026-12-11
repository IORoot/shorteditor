# Tagging explorer: a three-column tagging page

## Problem Statement

The Tagging tab is a single narrow column. It lists the added folders, and each folder's files appear only as counts and in the review and proposal cards. It cannot show which files have been tagged and which have not, nothing can be previewed before tagging, and it cannot filter or sort a folder's files. Scanning a folder, looking at its files and running tagging are all squeezed into one page.

From the user's perspective the tagging page should work like a file explorer. The user browses their folders, sees every file with its status and a thumbnail, previews a file before tagging it, and runs tagging from a panel beside the files.

## Solution

The Tagging tab becomes three columns:

- **Left, the explorer:** a tree of the folders the user has added to tagging. Each added folder expands to its subfolders. The user adds folders, scans a folder, and selects a folder to show its files.
- **Centre, the files:** every file in the selected folder, with its status, a thumbnail, and filters and sorting. It shows lists, a grid of thumbnails, or cards with more detail.
- **Right, the tagging panel:** collapsible. At the top, the details of the selected file. Below, the cards the page has today: options, runs, tags, review, proposals, proxy cache and unused tags.

Clicking a file selects it and shows its details, a preview, and the actions for it (Re-tag, Clear). Thumbnails are made on demand the first time a file scrolls into view, then cached, so untagged files can be seen before they are tagged. Images preview at a larger size. Videos show a still frame and play back the original read-only.

The current Tagging page is replaced by this layout, not kept alongside it.

## User Stories

### Layout

1. As a user, I want the Tagging tab to have three columns, so that I can browse folders, look at files and run tagging without leaving the page.
2. As a user, I want the left column to show my explorer, so that I can see the folders I have added to tagging.
3. As a user, I want the centre column to show the files in the folder I selected, so that I can see what is in it.
4. As a user, I want the right column to show the tagging controls, so that I can run and manage tagging while I look at files.
5. As a user, I want the right column to collapse, so that the centre has more room when I am not tagging.
6. As a user, I want the right column to reopen with the same contents, so that I do not lose my place when I collapse it.
7. As a user, I want the layout to fit a normal window size without the columns overlapping, so that I can use the page on a laptop.
8. As a user, I want the explorer and the centre to scroll on their own, so that a long tree does not push the files out of view.

### Explorer

9. As a user, I want to add a folder from the explorer, so that I can start tagging it without going somewhere else.
10. As a user, I want the explorer to show each added folder as a tree I can expand, so that I can see its subfolders.
11. As a user, I want the subfolders of an added folder to show as included under it, so that I know they will be tagged too.
12. As a user, I want to be unable to add a subfolder separately from its parent, so that the same files cannot be added twice.
13. As a user, I want to see the folders on disk under an added folder when I expand it, so that I can see what is there even before scanning.
14. As a user, I want to select a folder in the explorer, so that the centre shows only the files in that folder.
15. As a user, I want to select a subfolder, so that I can look at just that part of an added folder.
16. As a user, I want a Scan action on each added folder, so that I can register new files in that folder.
17. As a user, I want the Scan action to be unavailable while a scan of that folder is running, so that I do not start the same scan twice.
18. As a user, I want to see when a folder was last scanned, so that I know whether it is up to date.
19. As a user, I want a folder that has gone missing from disk to show as missing in the explorer, so that I know its files cannot be tagged.
20. As a user, I want to remove a folder from the explorer, so that I can stop tagging it.
21. As a user, I want removing a folder to say that its files stay in the library, so that I do not think I am deleting anything on disk.
22. As a user, I want the explorer to show the number of files in each folder, so that I can see how big each folder is.
23. As a user, I want the explorer to show how many files in each folder are pending, so that I know where tagging is still to do.

### Centre: the file list

24. As a user, I want to see every file in the selected folder, so that I know what is there.
25. As a user, I want each file to show its status (pending, tagged, out of date or missing), so that I can see which files are done.
26. As a user, I want a file's status to be obvious at a glance, so that I do not have to open each file to find out.
27. As a user, I want the list to load a page of files at a time, so that a folder with thousands of files still opens quickly.
28. As a user, I want more files to load as I scroll down, so that I can reach the end of a long folder without pressing a button.
29. As a user, I want to see how many files match my filters, so that I know how many I am looking at.
30. As a user, I want to switch between list, grid and card views, so that I can see the files as suits the task.
31. As a user, I want the list view to show the name, status, kind, size, date added and tag count, so that I can compare files in columns.
32. As a user, I want the grid view to show a thumbnail with the file name under it, so that I can recognise files by what they look like.
33. As a user, I want the card view to show a larger thumbnail with the name, status, kind, size and the top few tags, so that I can see what a file is tagged with.
34. As a user, I want the status shown on top of each thumbnail in the grid and card views, so that I can see which files are done while looking at pictures.
35. As a user, I want the view I chose to stay the same when I come back to the page, so that I do not have to choose it every time.

### Filters and sorting

36. As a user, I want to filter files by status, so that I can see only the pending files, or only the out-of-date ones.
37. As a user, I want to filter files by kind (image or video), so that I can deal with one kind at a time.
38. As a user, I want to filter files by a tag, so that I can see the files a tag has been applied to, which is what I need for pulling sets later.
39. As a user, I want the tag filter to pick from the tags that exist, so that I cannot mistype a tag name.
40. As a user, I want to choose whether the centre includes files from subfolders, so that I can look at one folder or at everything under it.
41. As a user, I want to combine filters, so that I can ask for, say, pending videos in one folder.
42. As a user, I want to clear all filters in one action, so that I can get back to the full folder quickly.
43. As a user, I want to sort by name, date added, size, status or number of tags, so that I can order the files usefully.
44. As a user, I want to sort in ascending or descending order, so that I can see the largest or newest first.
45. As a user, I want the filters and sort to stay the same when I come back to the page, so that my working view is kept.
46. As a user, I want the filters to keep working while more files load, so that a long list does not reset what I chose.
47. As a user, I want to see an empty-state message when no files match, so that I know it is not a fault.

### Selecting a file and its details

48. As a user, I want to click a file to select it, so that I can see its details.
49. As a user, I want the details of the selected file at the top of the right column, so that the file and its tags are visible together.
50. As a user, I want to see the file's tags, applied and queued for review, in the details, so that I know what the model decided.
51. As a user, I want to see the file's status and why it is out of date, in the details, so that I know whether to re-tag it.
52. As a user, I want a Re-tag action in the details, so that I can re-tag this file alone.
53. As a user, I want a Clear action for a missing file in the details, so that I can remove it from the library.
54. As a user, I want to use the arrow keys to move between files in the list, so that I can go through a folder without the mouse.
55. As a user, I want the details to stay on the file I selected when the list reloads, so that a refresh does not lose my place.
56. As a user, I want to deselect a file, so that the details panel goes back to the folder's summary.

### Previews

57. As a user, I want to preview an image before it is tagged, so that I can see what it is before the model sees it.
58. As a user, I want the preview of an image to be larger than the thumbnail, so that I can make out detail.
59. As a user, I want to preview a video before it is tagged, through a still frame, so that I can see what it shows without waiting for it to play.
60. As a user, I want to play a video in the details panel, so that I can watch the whole thing.
61. As a user, I want the video to play from the original file, so that what I watch is what is tagged.
62. As a user, I want playback never to change the original file, so that previewing cannot damage my footage.
63. As a user, I want a preview to show a clear message when a file cannot be read, so that I know it is not a fault in my list.
64. As a user, I want a preview to show a placeholder while it loads, so that the panel is not blank.
65. As a user, I want previews of files that are no longer on disk to show as missing, so that I know why nothing appears.

### Thumbnails

66. As a user, I want a thumbnail for each file as it scrolls into view, so that I can see what files are without opening them.
67. As a user, I want a placeholder while a thumbnail is being made, so that the grid does not jump around.
68. As a user, I want the thumbnail for a video to be a frame from part way through it, so that it is not a black frame at the start.
69. As a user, I want a thumbnail for a file that cannot be read to show a clear placeholder, so that I know it cannot be previewed.
70. As a user, I want a thumbnail to be made only once, so that scrolling back does not make it again.
71. As a user, I want a thumbnail to be kept when a file is re-tagged, so that re-tagging does not cost time.
72. As a user, I want a thumbnail to be remade if the file changes on disk, so that the picture matches the file.
73. As a user, I want thumbnails for files that have gone missing to stay available until the file is cleared, so that I can still see what they were.
74. As a user, I want thumbnails to be removed when their file is cleared from the library, so that they do not take up space for nothing.

### Running tagging

75. As a user, I want the Tag now and run controls to stay in the right column, so that I know where to start and stop tagging.
76. As a user, I want Scan to stay in the explorer, so that finding new files is separate from running the model.
77. As a user, I want to see tagging progress in the centre as well as in the right column, so that I can watch files change status.
78. As a user, I want a file's status to update in the centre as soon as it is tagged, so that I do not need to reload the page.
79. As a user, I want the explorer's pending counts to update when tagging finishes, so that the counts stay right.
80. As a user, I want every existing tagging action (options, runs, tags, review, proposals, proxy cache, unused tags) to be available in the right column, so that nothing is lost in the move.

### Scale and reliability

81. As a user, I want the page to stay responsive with a folder of many thousands of files, so that I can work with large footage libraries.
82. As a user, I want the page to keep working if a thumbnail or preview fails, so that one bad file does not stop the others.
83. As a user, I want an error in one part of the page not to blank the whole page, so that I can keep working.
84. As a user, I want a clear message when the explorer cannot read a folder, so that I know why it is empty.
85. As a user, I want tagging to continue while I browse, so that looking at files does not pause a run.
86. As a user, I want the page to keep the explorer, centre and right column in step after a scan, so that I see the new files without reloading.

## Implementation Decisions

- **Modules.** The tagging feature gains an explorer part (the folder tree), a file-list part (paging, filters, sorting and the three views), a preview part (image previews, video stills and playback), and a thumbnail part. The right column keeps the existing tagging cards. The page is rebuilt around the three columns.
- **Shared frame-grab.** The ffmpeg frame-grab and scaling code used by production thumbnails moves to the shared area so that both features use it. Production's output must not change. Tagging may not import from production, which is enforced by the architecture test.
- **Folder tree.** The explorer lists folders with the existing folder-browser endpoint, loading children on expand. Added folders are shown as roots. A folder under an added folder is shown as included, and adding it is refused.
- **Folder inclusion.** Adding a folder includes its subfolders, as the scanner already does. A subfolder selected in the explorer filters the centre to that path.
- **File list endpoint.** The existing file list gains paging with an opaque cursor and a page size of 200, and gains these query options: status (pending, tagged, out of date, missing), kind (image or video), tag identifier, folder identifier, subtree (include subfolders by path), and sort field plus direction (name, date added, size, status, tag count).
- **Sort stability.** Sorting uses a stable tie-breaker (file identifier), so paging is consistent when files change between pages.
- **Thumbnails.** Generated on demand when first requested, in a cache folder next to the tagging database, keyed by file identity and size. A thumbnail request for a file that is not yet cached generates it and returns the image. A file that cannot be read returns a not-available response and the UI shows a placeholder. Thumbnails are not regenerated on re-tag. A file whose size or modification time has changed gets a new thumbnail.
- **Image preview.** A larger still at a fixed maximum edge, cached the same way as thumbnails.
- **Video preview.** A still frame from part way through the video, cached. Playback streams the original file, read-only, with byte-range support so seeking works. The client gives a file identifier, never a path. The server serves only files registered in tagging.
- **Missing files.** Show in the list with status missing and no new thumbnail. Their existing thumbnails stay until the file is cleared.
- **Views and preferences.** Chosen view, filters and sort are remembered per user in the browser.
- **Selection.** Single selection. The selected file's details are loaded from the server and kept across list reloads.
- **Right column.** Built on the app's existing shell, which already supports a collapsible right section. It keeps the existing cards.
- **Live updates.** Tagging progress and scans trigger reloads of the explorer counts and the centre list, throttled so that a busy run does not reload the page continuously.
- **Architecture.** The tagging feature may import only itself and shared code. Any new shared code must not depend on a feature.
- **Errors.** A failed thumbnail, preview or folder read affects only its own tile, panel or node.

## Testing Decisions

- **What makes a good test.** Test what the user sees and what the server returns to a client, not the internal structure of the components or of the cache. A test should still pass if the thumbnail cache or the component tree were restructured.
- **Server seam.** The tagging HTTP API, exercised through the in-process test client with a temporary database and temporary folders, as the existing tagging tests do. This covers paging, every filter, every sort, the stable tie-breaker, thumbnails (generated once, not regenerated on re-tag, regenerated after the file changes, placeholder for an unreadable file), image preview size, video still, byte-range playback, the rule that only registered files are served, and that serving never writes to the original.
- **Shared frame-grab seam.** Its public function, tested with real ffmpeg where available and skipped otherwise, following the existing requires-ffmpeg marker. Production's thumbnail tests must still pass unchanged, which proves its output is unchanged.
- **Web seam.** The tagging page with a fake tagging API, as the existing tagging page tests and the run-card tests do. This covers the three columns, collapsing the right column, selecting a file and its details, the view switch, filters and sort passing the right query, paging on scroll, the empty state, placeholders, and the messages for a failed read.
- **Architecture test.** Must still pass, showing tagging does not import production.
- **Prior art.** Server: the existing tagging test files and their helpers, and the production thumbnail tests. Web: the existing tagging page tests, the run-card tests and their fake API.
- **Performance.** One test with a large folder (for example 20,000 files) asserts that the first page loads within a fixed time and that a second filter does not re-read the whole folder.

## Out of Scope

- Choosing files to build collections or sets. This page tags only.
- Bulk actions on many selected files (for example re-tagging a selection). Selection is single.
- Drag and drop between folders or into the explorer.
- Watching folders for changes. Scans remain manual.
- Editing tags from the centre. Tag editing stays in the existing review and tag cards.
- Thumbnails and previews for formats the local decoder cannot read, such as HEIC.
- Changes to production's thumbnail output and behaviour.
- Changes to how tagging decides tags, its models, its thresholds and its stamps.

## Further Notes

- The existing scan, run, review, proposal, proxy cache and unused-tag behaviour is kept. Only where it is shown changes.
- Thumbnail and preview caches are disposable. Deleting them only costs time to regenerate, and that should be stated in the proxy-cache style card if a clear action is added.
- A large folder's first page should appear quickly, so the list query must not count or load every file before returning.
- The design deliberately makes thumbnails on demand rather than at tagging time, so untagged files can be previewed as the user asked.
