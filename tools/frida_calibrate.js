/**
 * Calibrador: loguea llamadas a Protocol::send con hex del buffer interno.
 * Ejecutar con run_inject_hook.sh; atacá/targeteá un monstruo manualmente.
 */
"use strict";

const RECORDS_DIR = globalThis.RAMONIA_RECORDS || "/tmp/ramonia_records";
const LOG_PATH = RECORDS_DIR + "/inject_calibrate.log";

function log(msg) {
  const line = new Date().toISOString() + " " + msg;
  console.log("[calibrate] " + msg);
  try {
    const f = new File(LOG_PATH, "a");
    f.write(line + "\n");
    f.close();
  } catch (e) {
    /* ignore */
  }
}

function findModule() {
  return Process.enumerateModules().find(function (m) {
    return m.name.toLowerCase().indexOf("ramonia_gl") >= 0;
  });
}

function dumpBuffer(ptr, len) {
  const bytes = ptr.readByteArray(len);
  if (!bytes) return "";
  const view = new Uint8Array(bytes);
  let hex = "";
  for (let i = 0; i < view.length; i++) {
    hex += ("0" + view[i].toString(16)).slice(-2);
  }
  return hex;
}

function main() {
  const mod = findModule();
  if (!mod) {
    log("sin ramonia_gl");
    return;
  }
  const addr = mod.base.add(0x19d740);
  log("hook " + addr);
  Interceptor.attach(addr, {
    onEnter: function () {
      const protocol = ptr(this.context.ecx);
      const msgRef = this.context.esp.add(4).readPointer();
      const msgObj = msgRef.readPointer();
      log("Protocol*=" + protocol + " OutputMessage*=" + msgObj);
      for (let off = 0; off <= 32; off += 2) {
        try {
          const hex = dumpBuffer(msgObj.add(off), 24);
          log("  off " + off + ": " + hex);
        } catch (e) {
          break;
        }
      }
    },
  });
}

main();
