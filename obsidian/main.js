// Writes, previews and publishes blog posts from Obsidian.
// The vault is content/posts, and scripts/blog.py does the actual work.
const { MarkdownView, Menu, Modal, Notice, Plugin, Setting, SuggestModal } = require('obsidian');
const { execFile, spawn } = require('child_process');
const http = require('http');
const path = require('path');

const SITE = 'https://ratan.dev';
const PREVIEW = 'http://127.0.0.1:8000';
const STATES = { draft: 'Draft', live: 'Live', edited: 'Live, with unpublished edits' };

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

module.exports = class RatanDevPlugin extends Plugin {
  onload() {
    this.root = path.resolve(this.app.vault.adapter.getBasePath(), '..', '..');
    this.busy = false;
    this.lastCheck = 0; // Only the newest "is it live yet" check may report back.
    this.lastStatus = 0;

    const command = (id, name, action) =>
      this.addCommand({ id, name, callback: () => this.attempt(action) });
    command('new', 'New post', () => this.newPost());
    command('preview', 'Preview post', () => this.preview());
    command('publish', 'Publish or update post', () => this.publish());
    command('unpublish', 'Unpublish post', () => this.unpublishCurrent());
    command('unpublish-missing', 'Unpublish a deleted or renamed post', () => this.unpublishMissing());

    this.addRibbonIcon('send', 'ratan.dev', (event) => this.showMenu(event));
    this.statusBar = this.addStatusBarItem();
    this.statusBar.addClass('mod-clickable');
    this.registerDomEvent(this.statusBar, 'click', (event) => this.showMenu(event));

    const { workspace, vault } = this.app;
    this.registerEvent(workspace.on('file-open', () => this.updateStatus()));
    this.registerEvent(vault.on('modify', () => this.updateStatusSoon()));
    workspace.onLayoutReady(() => {
      this.updateStatus();
      this.registerEvent(vault.on('rename', (file, oldPath) => this.attempt(() => this.checkRename(file, oldPath))));
    });
  }

  onunload() {
    this.unloaded = true;
    clearTimeout(this.statusTimer);
    this.server?.kill();
  }

  // Talking to scripts/blog.py

  run(action, payload = {}) {
    const script = path.join(this.root, 'scripts', 'blog.py');
    return new Promise((resolve, reject) => {
      const options = { cwd: this.root, timeout: 300000, maxBuffer: 64 * 1024 * 1024 };
      execFile('python3', [script, action, JSON.stringify(payload)], options, (error, stdout, stderr) => {
        let result;
        try {
          result = JSON.parse(stdout);
        } catch {
          reject(new Error(stderr.trim().split('\n').pop() || error?.message || 'Something went wrong'));
          return;
        }
        if (result.error) reject(new Error(result.error));
        else resolve(result);
      });
    });
  }

  async attempt(action) {
    try {
      await action();
    } catch (error) {
      new Notice(error.message, 10000);
    }
  }

  // Runs one save, publish or preview at a time.
  async exclusively(message, action) {
    if (this.busy) throw new Error('Still working on the last thing. Try again in a moment.');
    this.busy = true;
    const notice = new Notice(message, 0);
    try {
      return await action();
    } finally {
      this.busy = false;
      notice.hide();
      this.updateStatus();
    }
  }

  // The open post, saved first so that nothing typed a moment ago is missed.
  async currentSource() {
    const file = this.app.workspace.getActiveFile();
    if (!file || file.extension !== 'md') throw new Error('Open a post first.');
    if (file.path !== file.name) throw new Error('Posts must be in the top folder, not inside another one.');
    for (const leaf of this.app.workspace.getLeavesOfType('markdown')) {
      if (leaf.view instanceof MarkdownView && leaf.view.file) await leaf.view.save();
    }
    return file.name;
  }

  // Status bar

  updateStatusSoon() {
    clearTimeout(this.statusTimer);
    this.statusTimer = setTimeout(() => this.updateStatus(), 1000);
  }

  async updateStatus() {
    const request = (this.lastStatus += 1);
    const file = this.app.workspace.getActiveFile();
    let text = 'ratan.dev';
    if (file?.extension === 'md' && file.path === file.name) {
      try {
        text = STATES[(await this.run('status', { source: file.name })).post.state];
      } catch (error) {
        text = 'Not ready';
        if (request === this.lastStatus) this.statusBar.setAttribute('aria-label', error.message);
      }
    }
    if (request !== this.lastStatus || this.unloaded) return;
    if (text !== 'Not ready') this.statusBar.setAttribute('aria-label', 'Preview or publish');
    this.statusBar.setText(text);
  }

  showMenu(event) {
    const menu = new Menu();
    const add = (title, icon, action) =>
      menu.addItem((item) => item.setTitle(title).setIcon(icon).onClick(() => this.attempt(action)));
    add('New post', 'file-plus', () => this.newPost());
    add('Preview post', 'eye', () => this.preview());
    add('Publish or update post', 'send', () => this.publish());
    add('Unpublish post', 'undo-2', () => this.unpublishCurrent());
    menu.showAtMouseEvent(event);
  }

  // Commands

  async newPost() {
    const title = await askTitle(this.app);
    if (!title) return;
    const { source } = await this.exclusively('Creating the post...', () => this.run('new', { title }));
    for (let tries = 0; tries < 50; tries += 1) {
      const file = this.app.vault.getFileByPath(source);
      if (file) {
        const leaf = this.app.workspace.getLeaf(false);
        await leaf.openFile(file);
        const { editor } = leaf.view;
        editor?.setCursor(editor.lastLine(), 0);
        editor?.focus();
        return;
      }
      await wait(100);
    }
    new Notice(`Created ${source}. Open it from the file list.`);
  }

  async preview() {
    const source = await this.currentSource();
    const { post } = await this.exclusively('Building the preview...', async () => {
      const result = await this.run('preview', { source });
      await this.startServer();
      return result;
    });
    if (post.warnings.length) new Notice(post.warnings.join('\n'), 10000);
    window.open(`${PREVIEW}/${post.page}`);
  }

  async publish() {
    const source = await this.currentSource();
    const { post } = await this.run('status', { source });
    if (post.state === 'live') {
      new Notice('This post is already live, with no new changes.');
      return;
    }
    if (!post.body) throw new Error('This post has no text yet.');
    const isNew = post.state === 'draft';
    const agreed = await confirm(this.app, {
      title: isNew ? `Publish "${post.title}"?` : `Update "${post.title}"?`,
      lines: [
        isNew ? 'Anyone will be able to read it on ratan.dev.' : 'Your changes will replace the version on ratan.dev.',
        'The note itself, including any %%comments%%, will be visible on GitHub.',
        ...post.warnings,
      ],
      button: isNew ? 'Publish' : 'Update',
    });
    if (!agreed) return;
    const { designPending } = await this.exclusively('Publishing...', () => this.run('publish', { source }));
    if (designPending) {
      new Notice('It uses the live design, because newer design changes on this computer are not pushed yet.', 10000);
    }
    await this.watchDeploy(source, 'Live on ratan.dev. Click to open it.', `${SITE}/${post.page}`);
  }

  async unpublishCurrent() {
    const source = await this.currentSource();
    await this.unpublish(source, source);
  }

  async unpublishMissing() {
    const { missing } = await this.run('list');
    if (!missing.length) {
      new Notice('Every live post still has its file here.');
      return;
    }
    const source = await choose(this.app, missing.map((post) => post.source));
    if (source) await this.unpublish(source, source);
  }

  async unpublish(source, name) {
    const agreed = await confirm(this.app, {
      title: 'Unpublish this post?',
      lines: [`This takes ${name} off ratan.dev. Any copy on this computer stays, and so does the GitHub history.`],
      button: 'Unpublish',
    });
    if (!agreed) return;
    await this.exclusively('Unpublishing...', () => this.run('unpublish', { source }));
    await this.watchDeploy(source, 'It is off ratan.dev.');
  }

  async checkRename(file, oldPath) {
    this.updateStatusSoon();
    if (file.extension !== 'md') return;
    const { missing } = await this.run('list');
    if (missing.some((post) => post.source === oldPath)) {
      new Notice(
        'A post gets its web address from its file name. The old address is still live, and publishing this ' +
          'note adds a second one. Rename it back, or run "Unpublish a deleted or renamed post".',
        15000,
      );
    }
  }

  // GitHub takes a minute or so to update the site after a publish.
  async watchDeploy(source, message, url = '') {
    const check = (this.lastCheck += 1);
    const waiting = new Notice('Sent to GitHub. Waiting for ratan.dev to update...', 0);
    try {
      for (let tries = 0; tries < 60; tries += 1) {
        const { deployed } = await this.run('deployed', { source }).catch(() => ({}));
        if (check !== this.lastCheck || this.unloaded) return;
        if (deployed) {
          const notice = new Notice(message, 15000);
          if (url) notice.messageEl.addEventListener('click', () => window.open(url));
          return;
        }
        await wait(4000);
        if (check !== this.lastCheck || this.unloaded) return;
      }
      new Notice('It is on GitHub, but the site has not updated yet. Check it again in a few minutes.', 15000);
    } finally {
      waiting.hide();
    }
  }

  // Preview needs the local test site. This starts it unless it is already running.
  async startServer() {
    if (await isServerUp()) return;
    this.server = spawn('python3', [path.join(this.root, 'scripts', 'admin_server.py'), '--stop-with-parent'], {
      cwd: this.root,
      stdio: ['pipe', 'ignore', 'ignore'],
    });
    this.server.on('error', () => {});
    for (let tries = 0; tries < 50; tries += 1) {
      await wait(100);
      if (await isServerUp()) return;
    }
    throw new Error('Could not start the test site.');
  }
};

function isServerUp() {
  return new Promise((resolve) => {
    const request = http.get(`${PREVIEW}/api/defaults`, { timeout: 2000 }, (response) => {
      response.resume();
      resolve(response.statusCode === 200);
    });
    request.on('timeout', () => request.destroy());
    request.on('error', () => resolve(false));
  });
}

// Dialogs. Each resolves when it closes, with nothing if it was dismissed.

function askTitle(app) {
  return new Promise((resolve) => {
    const modal = new Modal(app);
    let title = '';
    let accepted = false;
    const accept = () => {
      if (!title.trim()) return;
      accepted = true;
      modal.close();
    };
    modal.titleEl.setText('New post');
    new Setting(modal.contentEl).setName('Title').addText((text) => {
      text.onChange((value) => (title = value));
      text.inputEl.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && !event.isComposing) {
          event.preventDefault();
          accept();
        }
      });
    });
    new Setting(modal.contentEl).addButton((button) => button.setButtonText('Create').setCta().onClick(accept));
    modal.onClose = () => resolve(accepted ? title.trim() : '');
    modal.open();
  });
}

function confirm(app, { title, lines, button }) {
  return new Promise((resolve) => {
    const modal = new Modal(app);
    let agreed = false;
    modal.titleEl.setText(title);
    for (const line of lines) modal.contentEl.createEl('p', { text: line });
    new Setting(modal.contentEl)
      .addButton((item) => item.setButtonText('Cancel').onClick(() => modal.close()))
      .addButton((item) =>
        item
          .setButtonText(button)
          .setCta()
          .onClick(() => {
            agreed = true;
            modal.close();
          }),
      );
    modal.onClose = () => resolve(agreed);
    modal.open();
  });
}

function choose(app, names) {
  return new Promise((resolve) => {
    const modal = new (class extends SuggestModal {
      getSuggestions(query) {
        return names.filter((name) => name.toLowerCase().includes(query.toLowerCase()));
      }
      renderSuggestion(name, element) {
        element.setText(name);
      }
      onChooseSuggestion(name) {
        resolve(name);
      }
      onClose() {
        // Obsidian closes the list just before it reports the choice.
        setTimeout(() => resolve(''), 0);
      }
    })(app);
    modal.setPlaceholder('Which post?');
    modal.open();
  });
}
