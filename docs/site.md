# Read the manual in a browser

The HTML manual and the [PDF](print-manual.md) use the same chapters. Choose HTML when you want to move between a lesson, a diagram and the reference for a particular setting. A complete copy of the site can travel with your results so future readers see the instructions you followed.

## Read an existing copy

Extract the entire guide archive before opening `index.html`. The diagrams and chapter links are relative to that page. If the first page opens but a diagram is missing, check that the `docs` subdirectory is still beside it.

A browser may prevent the search index from loading over a local file connection. To use search, open a terminal in the directory containing the extracted `index.html` and run the following command.

```sh
python -m http.server 8000 --bind 127.0.0.1
```

Open [the local site](http://127.0.0.1:8000/) in a browser on the same machine. Press Ctrl+C in the terminal to stop serving it. Choose another port if 8000 is occupied. You can read the chapters and diagrams offline. Links to papers and source code require a connection.

## Build a guide for a particular revision

Start in the source directory containing `mkdocs.yml`. Activate a Python 3.11 environment and install the documentation extra. Building the website does not start SUMO.

```sh
python -m pip install -e ".[docs]"
python examples/build_docs.py
```

The script stages the public Markdown chapters and their assets in a temporary directory. It rewrites repository links and asks MkDocs to check the result. If a referenced image is missing, fix its path in the original chapter and rebuild. Edits made directly in the output folder disappear at the next build.

The output begins at `.venv/site/index.html`. Copy the contents of `.venv/site` as a unit when preparing a static host such as GitHub Pages. Keep the matching source revision with the experiment record. Building the site locally does not deploy it or include private experiment directories.
