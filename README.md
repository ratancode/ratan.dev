# ratan.dev

A small static blog with generated HTML pages and a local publishing UI.

## Publishing from the browser

Start the local admin server:

```sh
python3 scripts/admin_server.py
```

Then open:

```text
http://127.0.0.1:8000/admin/
```

From there you can:
- write a post in the browser
- click **Publish Post**
- automatically create the source file in `content/posts/`
- regenerate `post/*.html`, `index.html`, and `rss.xml`

## Supported post formatting

Write posts using this lightweight markdown-style syntax:
- paragraphs
- headings with `#` through `######`
- bullet lists with `- item` or `* item`
- fenced code blocks with triple backticks
- links like `[text](https://example.com)`

Example:

````md
# My New Post

This is an intro paragraph with a [link](https://example.com).

## Section

- first point
- second point

```text
print("hello world")
```
````

## Writing source files manually

If you ever want to create a post without the browser, add a file in `content/posts/` named like:

`YYYY-MM-DD-your-slug.md`

Example:

```md
---
title: My New Post
date: 2026-08-02
description: A short summary for the page metadata.
---

Write your post here.
```

## Generate the site manually

Run:

```sh
python3 scripts/generate-site.py
```

This will:
- generate HTML files into `post/`
- rebuild `index.html`
- generate `rss.xml`

## Notes

- The browser admin page is a local authoring tool, not a public login system.
- Posts created in the admin UI are saved into `content/posts/`.
- The generated HTML files in `post/` are overwritten if their slug matches.
- The publish UI currently derives the slug from the title.
