const PATHS = {
  play: '<path fill="currentColor" d="M8 5.7v12.6c0 .8.9 1.3 1.6.9l9.9-6.3a1 1 0 0 0 0-1.7L9.6 4.8A1 1 0 0 0 8 5.7z"/>',
  pause: '<path fill="currentColor" d="M7 4.8h3.4v14.4H7zM13.6 4.8H17v14.4h-3.4z"/>',
  stop: '<rect x="6.5" y="6.5" width="11" height="11" rx="1.8" fill="currentColor"/>',
  retry: '<path d="M20 11a8 8 0 1 0-2.4 5.7"/><path d="M20 4.5v6.5h-6.5"/>',
  trash: '<path d="M4 7h16"/><path d="M9.5 7V5h5v2"/><path d="M6.5 7l.9 13h9.2l.9-13"/>',
  chevron: '<path d="M6 9.5l6 6 6-6"/>',
  target: '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2.3" fill="currentColor"/>',
  download: '<path d="M12 4v11"/><path d="M7 10.5l5 5 5-5"/><path d="M5 20h14"/>',
  list: '<path d="M8 6h12M8 12h12M8 18h12"/><circle cx="4" cy="6" r="1.2" fill="currentColor"/><circle cx="4" cy="12" r="1.2" fill="currentColor"/><circle cx="4" cy="18" r="1.2" fill="currentColor"/>',
  clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4.2l2.8 1.8"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  volume: '<path d="M4 9.5h3.5L13 5v14l-5.5-4.5H4z"/><path d="M16.5 9a4 4 0 0 1 0 6"/>',
};

export function icon(name, size) {
  const body = PATHS[name] || "";
  const dims = size ? ` width="${size}" height="${size}"` : "";
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${dims}>${body}</svg>`;
}
