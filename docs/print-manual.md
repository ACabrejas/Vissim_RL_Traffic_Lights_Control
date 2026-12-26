# Keep a printable copy with an experiment

Someone reopening a study may need the precise meaning of a reward, the settings accepted by a previous release or the order of features in an observation. Keep the PDF from the software revision used to run that study. Save the matching HTML archive alongside it if you need to zoom in on Workbench screenshots or follow local chapter links. Check both files against the release checksums. Give it a filename that includes the version or commit and record that identifier in your experiment notes.

## Build the PDF

Open a terminal in the source checkout and activate its Python environment. The print extra installs the Markdown reader, Typst compiler and PDF inspection tools. If you only want to read an existing PDF, a PDF viewer is sufficient.

```sh
python -m pip install -e ".[print]"
python examples/build_manual.py
```

The script reads the chapter order from `mkdocs.yml`, embeds the diagrams and builds a contents page and reward index. It checks the compiled file before replacing `dist/JunctionRL-manual.pdf`. Look for the number of chapters, rewards and pages in the build message. Open the contents and follow an entry to check that your reader supports internal links.

For an editorial proof, use a separate output path so an earlier copy stays available for comparison.

```sh
python examples/build_manual.py --output runs/proof/manual.pdf
```

Check long table headings, line wrapping in commands and the units on each figure. Correct problems in the source chapter or the print template and rebuild. The [HTML edition](site.md) uses the same text. A printed page cannot play a simulator recording, so keep the [film](films.md) and its settings with the study that produced it.
