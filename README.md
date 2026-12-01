# Krita Spritesheet Exporter

Name frame ranges in the exporter and turn your Krita animation into a single PNG spritesheet and a matching JSON file. Each animation gets one row. Each timeline frame gets one full-canvas cell, including holds. A planted foot stays at the same pixel even when a sword extends past the character.

![The export dialog in Krita showing the attack row and its fourth cell, timeline frame 13, with the sword flashing white.](docs/export-dialog.png)

## Install

Tested on **Krita 5.2.13 for Windows**. Use a desktop build of Krita 5 with Python plugins and PyQt5. Krita supplies the runtime.

1. Download **krita-spritesheet-exporter-1.0.0.zip** from the release assets and leave it zipped. If you have the source checkout, you can build that ZIP using the command below.
2. In Krita, choose **Tools → Scripts → Import Python Plugin from File…** and select the ZIP. Confirm activation if prompted. Importing an update to the same plugin will prompt to replace the earlier version.
3. Restart Krita. If the action is missing, enable **Export Spritesheet** under **Settings → Configure Krita… → Python Plugin Manager**, then restart once more.
4. Open an animation and choose **Tools → Export Spritesheet…**. To assign a shortcut, search for **Export Spritesheet** under **Settings → Configure Krita… → Keyboard Shortcuts**.

## Export an animation

The initial row covers the document’s playback range. Give it a name, edit the inclusive start and end, then add and reorder rows. Select a row to scrub its frames or play it at the document’s FPS. The exporter remembers the rows for that document during the session.

Choose **Export** and a PNG destination. The exporter composites visible layers from a temporary copy of the open document, including unsaved artwork. It keeps the source canvas placement and transparency, and asks before replacing an existing PNG or JSON. Your drawing stays on the selected frame and layer.

The PNG uses 8-bit RGBA pixels. The exporter limits the uncompressed sheet to 1 GiB. If a sheet exceeds the limit, split its animations into separate exports or use a smaller canvas.

### Check the sword flash

Open [the example document](examples/sword-flash.kra). It has a 64 × 64 canvas at 12 FPS. Enter these rows in order.

| Name | Start | End | Expected result |
| --- | ---: | ---: | --- |
| idle | 0 | 5 | Six cells with the held pose |
| walk | 6 | 9 | Four held poses, then two transparent cells |
| attack | 10 | 15 | Normal, normal, normal, **flash**, normal, normal |

The blade flashes on timeline frame 13. Change the attack start to **11** and the white flash moves to the **third** preview and output cell. The labels idle and walk in this timing fixture deliberately use the same pose.

![The exported sheet with three rows of robot sprites. Two transparent cells end the walk row.](examples/sword-flash.png)

### Read the output in a game

The [example JSON](examples/sword-flash.json) describes a 384 × 192 sheet with six columns and three rows. Row and column indices start at zero. For the attack animation, the fourth cell starts at pixel **(192, 128)**.

| JSON field | Meaning |
| --- | --- |
| `version`, `image` | Metadata format version and filename of the companion PNG |
| `fps` | Frames per second for playback |
| `cell_width`, `cell_height` | Width and height of every cell, in pixels |
| `columns`, `rows`, `sheet_width`, `sheet_height` | Overall grid and image dimensions |
| `animations[].name`, `.row` | Animation name and its zero-based row |
| `animations[].frame_count` | How many cells to play from the left, excluding transparent padding |
| `animations[].source_start`, `.source_end` | Inclusive frame numbers from the Krita timeline |

## Build and test

Build the installable ZIP from the repository root.

```sh
python tools/build_plugin.py
```

The build uses the Python standard library and writes the ZIP to `dist/`. To run the tests, install PyQt5 in your development environment and start the test suite.

```sh
python -m pip install PyQt5==5.15.11
python -m unittest discover -s tests -v
```

The Windows GitHub Actions workflow runs the tests and builds the installable ZIP. For a release, set the version in `export_spritesheet.desktop`, update the download filename above, and attach the ZIP from `dist/` as a release asset.

## License

The plugin and original example artwork are distributed under the [GNU General Public License, version 3 or later](LICENSE). The unmodified sRGB color profile embedded in the example document is copyright 2015 Elle Stone and licensed separately under [Creative Commons Attribution-ShareAlike 3.0 Unported](https://creativecommons.org/licenses/by-sa/3.0/). [Color profile source](https://ninedegreesbelow.com/photography/lcms-make-icc-profiles.html).
