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
- write a post and **Save Draft**, which keeps it on this computer
- click an existing post to edit it
- **Publish to ratan.dev**, which puts that one post on the live site
- **Unpublish** a post, which takes it off the live site but keeps it as a draft

Saving creates the source file in `content/posts/` and rebuilds the local
preview of the site at http://127.0.0.1:8000. Publishing commits and pushes only
the chosen post, using your SSH key for GitHub, so other drafts stay private.
Everything published remains in the public GitHub history, even after unpublishing.

## Writing in Obsidian

`content/posts` is also an Obsidian vault, and `obsidian/` is a plugin for it.
To set it up on a new computer:

1. Link the plugin into the vault, from the repo folder:

   ```sh
   mkdir -p content/posts/.obsidian/plugins
   ln -s ../../../../obsidian content/posts/.obsidian/plugins/ratan-dev
   ```

2. In Obsidian, choose **Open folder as vault** and pick `content/posts`.
3. Turn on community plugins and enable **ratan.dev**.
4. In Settings, under Files and links, save attachments in a folder named `images`.
   Under Editor, turn on **Strict line breaks**, so notes look like the site.

The paper plane icon and the status bar at the bottom right open a menu to
create, preview, publish and unpublish posts. The commands are in the command
palette too. The plugin runs `scripts/blog.py`, just like the admin page.

## Supported post formatting

- paragraphs, headings, **bold**, *italics*, ~~strikethrough~~, ==highlights==
- bullet, numbered, nested and task lists
- quotes, callouts, tables, horizontal lines, inline code and code blocks
- links, bare web addresses, and links to other posts like `[[2026-12-27-code-is-friction]]`
- images in the vault, like `![[photo.png]]` or `![[photo.png|300]]` for a set width

Footnotes, math and embedded notes are not supported. `%%comments%%` are left off
the page, but the note itself is public on GitHub once published.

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
- A new post's web address comes from its title. Editing a post keeps its address, even if the title changes.
