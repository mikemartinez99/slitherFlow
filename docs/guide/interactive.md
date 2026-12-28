# Interactive page

Add `--html` to get a web page of your map. Point at a station and it shows the Snakemake rule behind it, so readers can go from the figure to the code.

![The miRNA-seq map's interactive page, with the Trimming station's rule pinned open](../examples/interactive/mirnaseq_trimming.png)

*The [miRNA-seq map](../examples.md#mirna-seq) after clicking the Trimming station. ([YAML file](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/interactive/mirnaseq_interactive.yaml))*

```shell
slitherflow my-pipeline_subway.yaml --html --project path/to/pipeline
```

`--project` is the pipeline's folder, the one with the `Snakefile` or `workflow/Snakefile` in it. Without it, slitherFlow looks in the folder the YAML file is in. If you're drafting from the pipeline's folder, you don't need it:

```shell
slitherflow path/to/pipeline --html
```

The page is a single file that loads nothing from the internet, so you can email it, attach it to a paper or put it on a website.

!!! warning "The page contains your code"
    Anyone you give the page to can read the rules on it. It's also a copy, so write it again after you change the pipeline.

## Using the page

Click a station to keep its rule open. You can then scroll it, copy the code, or copy a link to that step. Press Esc or × to close it.

Zoom with the buttons, a pinch, a double-click, or Ctrl or ⌘ and scroll, and drag to move around. The ? button lists the keyboard shortcuts. On a phone, a wide map opens at its left end, and Fit shows all of it. Printing the page prints the whole map.

It has to be opened in a browser. If the map is shown as an image, as in a GitHub README, pointing at it does nothing.

## Link to a step

**Copy link** gives you an address such as `map.html#rule=trim_reads`, which opens the page zoomed in on that step with its rule showing.

## Link to your repository

Add the repository's address to the YAML file, and each rule on the page links to its line on GitHub or GitLab:

```yaml
repo: https://github.com/me/my-pipeline
```

If you've pushed the commit your pipeline is on, the links go to exactly that version. If not, they go to the default branch, where the lines may have moved. To choose a branch or tag, use `repo: {url: https://github.com/me/my-pipeline, ref: v1.0}`.

## If a station has no code

slitherFlow lists the stations it couldn't find a rule for. Drafts include each station's `rule:`, but if you added a station by hand, add the key yourself:

```yaml
  - {name: "Trimming", tool: "cutadapt", rule: trim_reads}
```

Without `rule:`, slitherFlow goes by the station's name, which works if it's still the rule's name (`trim_reads`) or the draft's version of it (`Trim reads`).

??? info "What the page includes"
    - The rule as written, with its file and line. If it runs a `script:`, the script is there too.
    - For a rule made with `use rule a as b with:`, rule `a` as well.
    - Nothing from outside the pipeline's folder. If a rule's script, or a `Snakefile` or `.smk` file, links to somewhere else, it's left out and slitherFlow tells you.
    - Not rules that only exist in a `module` (`use rule * from other_workflow`), which it can't find.

The interactive page was contributed by [Tom Willis](https://github.com/twillis209) in [#16](https://github.com/mikemartinez99/slitherFlow/pull/16).
