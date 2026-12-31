export const sampleSnapshot = Object.freeze({
  checkedAt: "Today · 09:41",
  sources: Object.freeze([
    Object.freeze({ id: "pacman", label: "Pacman", status: "success", count: 12 }),
    Object.freeze({ id: "aur", label: "AUR", status: "success", count: 4 }),
    Object.freeze({ id: "flatpak", label: "Flatpak", status: "unavailable", count: 0, reason: "Not configured in sample" }),
  ]),
});

export function getTotal(snapshot) {
  return snapshot.sources.reduce((sum, source) => sum + source.count, 0);
}
