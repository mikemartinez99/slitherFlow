# Interactive page

`--html` writes an interactive page next to the map. When you point at a station, it shows the Snakemake rule behind that station. Click a station to keep its rule open: you can then scroll it, copy the code, or copy a link to that step. Press Esc or × to close it. The page fills the window: zoom with the + / − / Fit buttons, a pinch, Ctrl or ⌘ + scroll, a double-click or the `+`, `-` and `0` keys, and drag, scroll or use the arrow keys to move around a big map. The ? button (or the `?` key) lists all of this on the page. Printing the page prints the whole map. On a phone, a wide map starts at its left end, big enough to read; Fit shows the whole map.

![The miRNA-seq map's interactive page, with the Trimming station's rule pinned open](../examples/interactive/mirnaseq_trimming.png)

*The [miRNA-seq map](../examples.md#mirna-seq) after clicking the Trimming station: the panel shows rule `trimming` from the pipeline's `Snakefile`, with buttons to copy the code or a link to this step. Spec: [`mirnaseq_interactive.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/interactive/mirnaseq_interactive.yaml).*

```shell
slitherflow render my-pipeline_subway.yaml --html --project path/to/pipeline
slitherflow auto path/to/pipeline --html          # auto already knows where the pipeline is
```

- **What the page shows:** each rule's code as written, with its file and line. If the rule runs a `script:`, the page shows the script too. Nothing from outside the project folder goes on the page: a script there, or a Snakefile or .smk file that links to a file there, is left out, and `slitherflow` says which. For a rule made with `use rule a as b with:`, the page also shows rule `a`. Rules that only exist inside a `module` (`use rule * from other_workflow`) aren't found.
- **How stations find their rule:** by their `rule:` key, which drafts now fill in:

    ```yaml
      - {name: "Trimming", tool: "cutadapt", rule: trim_reads}
    ```

    A station without one is matched by its name, if it is still the rule's name (`trim_reads`) or the draft's version of it (`Trim reads`). The command lists any stations it couldn't match.
- **Where the code comes from:** `--project` is the folder with the `Snakefile` (or `workflow/Snakefile`). Without it, `render` looks in the spec's folder.
- **What you can do with the page:** it is one self-contained file, with nothing loaded from the internet. You can email it, attach it to a paper or put it on a website.
- **Linking to a step:** a page address ending in `#rule=<rule name>`, such as `map.html#rule=trim_reads`, opens the page zoomed in on that step with its rule shown. **Copy link** gives you this address.
- **Linking to the code:** add your repository's address to the spec, and each rule's file and line on the page links to that line on GitHub or GitLab:

    ```yaml
    repo: https://github.com/me/my-pipeline
    ```

    The links go to the commit the pipeline is at when you write the page, if you have pushed that commit, so the lines match. Otherwise they go to the repository's default branch, where the lines may have moved. To link to a branch or tag instead, give `repo: {url: https://github.com/me/my-pipeline, ref: v1.0}`.

!!! note
    The page holds a copy of the code from when it was written, so write it again after you change the pipeline. Anyone you give the page to can read that code. The SVG, PNG and PDF don't change. Hovering only works when the page is opened in a browser, not when it is shown as an image (as GitHub shows a README's images).


The interactive page was contributed by [Tom Willis](https://github.com/twillis209) in [#16](https://github.com/mikemartinez99/slitherFlow/pull/16).
