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

export const samplePackages = [
  { source: "pacman", label: "Pacman", name: "sample-audio", installed: "1.2", available: "1.3" },
  { source: "pacman", label: "Pacman", name: "sample-fonts", installed: "2.0", available: "2.1" },
  { source: "aur", label: "AUR", name: "sample-theme", installed: "0.8", available: "0.9" },
];
