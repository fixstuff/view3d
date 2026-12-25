# view3d

Turns a 3D model or a KiCad board into **one HTML file** you can rotate, zoom and take apart in a
browser. Everything is inside the file: it opens offline, with nothing to install, on a computer or
a phone.

    ./view3d.py board.kicad_pcb board.html --title "My board"
    ./view3d.py model.glb model.html

| Button | Does |
|---|---|
| Iso, Top, Bottom, Front, Back, Side | Standard views |
| Hide components, Transparent | Parts off, or see-through; sliders set the exact amount |
| IPB | Illustrated parts breakdown: the model pulled apart, with numbers that match the parts list |
| Layers | A board's copper layers, spread apart and switched one by one |
| Measure | Distance between two clicks |
| PCB | The board flat, layer by layer. Click a track, via or pad and its whole net lights up, with its pins, length and widths; or search for a net by name. Print gives one page per copper layer at true size, to lay on the real parts |
| Schematic | The sheets, sharing the selection with the model: pick a part in one and find it in the other. Print gives every sheet its own page, or a PDF |
| Print | In 3D: the view as it stands on one page, and in the breakdown a list of the numbered parts. In PCB and Schematic: see above |

Click a part, or its line in the parts list, to see what it is, zoom to it or hide it. The list can
be searched, and each group switched off.

## Models

- **`.kicad_pcb`**: parts come out of KiCad in 3D. Copper, solder mask and lettering are drawn from
  KiCad's own plots, so they stay sharp and the file stays small. Parts are grouped by schematic
  sheet. Set `KICAD9_3DMODEL_DIR` (or whichever your board uses) to the 3D library; parts without a
  model are listed when it runs. The schematic beside the board goes in too (`--schematic` names
  another, or `none`).
- **`.glb`**: every named node is a part. FreeCAD, Blender and most CAD programs can save this format.

`--config FILE.json` adds facts, notes, part descriptions, and *builds*: buttons that show one model
in several versions, each hiding some parts. See the top of `view3d.py`.

## If it stays on a message

Mail, chat and Quick Look previews do not run the page. Save the file and open it with Safari,
Chrome, Edge or Firefox.

## Needs

Python 3 with numpy and Pillow. For boards also `kicad-cli` (10 or later) and `pdftoppm`.

`vendor/` holds three.js r160 and its OrbitControls (MIT licence, © Three.js Authors).

## Test

    python3 test_view3d.py

## License

MIT. See [LICENSE](LICENSE), and [vendor/LICENSE](vendor/LICENSE) for three.js. The pages it makes
contain code from both; your model stays yours.
