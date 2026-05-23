"use strict";
// Probe mínimo: ¿Frida puede leer memoria y ver ramonia_gl?
console.log("pid=" + Process.id + " arch=" + Process.arch + " platform=" + Process.platform);
const mods = Process.enumerateModules();
console.log("modules=" + mods.length);
const game = mods.filter(function (m) {
  return m.name.toLowerCase().indexOf("ramonia") >= 0;
});
if (game.length) {
  game.forEach(function (m) {
    console.log("GAME " + m.name + " base=" + m.base + " size=" + m.size);
  });
} else {
  console.log("sin modulo ramonia — listando primeros 12:");
  mods.slice(0, 12).forEach(function (m) {
    console.log("  " + m.name);
  });
}
