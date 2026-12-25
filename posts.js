// Opens a post in place on the home page, directly under its headline.
// The other headlines are hidden while reading and return when it closes.
// Without JavaScript the headlines are ordinary links to the post pages.
(() => {
  const loadedPath = location.pathname;
  const list = document.querySelector(".post-list");

  if (!list) {
    // Post page: after a reload, Back can change the URL without loading the page.
    addEventListener("popstate", () => {
      if (location.pathname !== loadedPath) location.reload();
    });
    return;
  }

  const homeTitle = document.title;
  const links = [...list.querySelectorAll(".post-row a")];
  const entryOf = (link) => link.closest(".post-entry");
  const loaded = new Map(); // link -> { title, body }
  let open = null;
  let listScroll = 0;

  async function load(link) {
    const response = await fetch(link.href);
    if (!response.ok) throw new Error(`${response.status} for ${link.href}`);
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    const body = document.importNode(page.querySelector(".post-body"), true);
    loaded.set(link, { title: page.title, body });
  }

  function show(link) {
    if (open) loaded.get(open).body.remove();
    else listScroll = scrollY;

    links.forEach((other) => (entryOf(other).hidden = other !== link));
    entryOf(link).append(loaded.get(link).body);
    scrollTo({ top: 0, behavior: "instant" });
  }

  function showList() {
    loaded.get(open).body.remove();
    links.forEach((link) => (entryOf(link).hidden = false));
    scrollTo({ top: listScroll, behavior: "instant" });
    open.focus({ preventScroll: true });
  }

  // Makes the page match the current URL.
  async function sync() {
    const current = () => links.find((link) => link.pathname === location.pathname) ?? null;
    const link = current();
    if (link && !loaded.has(link)) {
      try {
        await load(link);
      } catch {
        location.reload(); // Fall back to the real page for this URL.
        return;
      }
    }
    // The URL may have changed again while the post was loading.
    if (link !== current() || link === open) return;

    if (link) show(link);
    else showList();
    open = link;
    links.forEach((item) => item.setAttribute("aria-expanded", String(item === open)));
    document.title = open ? loaded.get(open).title : homeTitle;
  }

  history.scrollRestoration = "manual";
  links.forEach((link) => link.setAttribute("aria-expanded", "false"));

  list.addEventListener("click", (event) => {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const clicked = event.target.closest(".post-row a, .back-link");
    if (!clicked) return;
    event.preventDefault();
    const closing = clicked === open || clicked.matches(".back-link");
    history.pushState(null, "", closing ? "/" : clicked.href);
    sync();
  });

  addEventListener("popstate", sync);
  sync();
})();
