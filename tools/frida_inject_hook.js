/**
 * Hook Frida — Ramonia (Wine, PE32) — inyección pre-XTEA vía Protocol::send.
 *
 * Flujo:
 * 1. Engancha Protocol::send (RVA en ramonia_hook_addrs.json).
 * 2. Captura instancia ProtocolGame* + layout del OutputMessage al ver 0xC0/0xA1.
 * 3. Lee inject_pending.hex del macro y reenvía por el mismo send interno.
 *
 * Uso: tools/run_inject_hook.sh [records_dir]
 */

"use strict";

const ADDRS_FILE = "ramonia_hook_addrs.json";
const POLL_MS = 200;

const RECORDS_DIR = globalThis.RAMONIA_RECORDS || "/tmp/ramonia_records";
const PENDING = RECORDS_DIR + "/inject_pending.hex";
const CALIBRATION = RECORDS_DIR + "/inject_hook_state.json";

const state = {
  module: null,
  addrs: null,
  protocol: null,
  msgTemplate: null,
  bufferOffset: 8,
  writePosOffset: 20,
  headerSize: 2,
  sendFn: null,
  hooked: false,
  lastPending: "",
  lastInjectOk: false,
  injectCount: 0,
  protocolLogged: false,
  waitingLogged: false,
};

function log(msg) {
  console.log("[ramonia-inject] " + msg);
}

function loadJson(path) {
  try {
    const f = new File(path, "r");
    const text = f.readAll();
    f.close();
    return JSON.parse(String(text));
  } catch (e) {
    return null;
  }
}

function saveState() {
  try {
    const payload = JSON.stringify(
      {
        protocol: state.protocol ? state.protocol.toString() : null,
        bufferOffset: state.bufferOffset,
        writePosOffset: state.writePosOffset,
        headerSize: state.headerSize,
        injectCount: state.injectCount,
        ts: Date.now() / 1000,
      },
      null,
      2
    );
    const f = new File(CALIBRATION, "w");
    f.write(payload);
    f.close();
  } catch (e) {
    log("no pude escribir " + CALIBRATION + ": " + e);
  }
}

function findGameModule() {
  const mods = Process.enumerateModules();
  for (let i = 0; i < mods.length; i++) {
    const n = mods[i].name.toLowerCase();
    if (n.indexOf("ramonia_gl") >= 0 || n === "ramonia_gl.exe") {
      return mods[i];
    }
  }
  for (let j = 0; j < mods.length; j++) {
    if (mods[j].path.toLowerCase().indexOf("ramonia_gl") >= 0) {
      return mods[j];
    }
  }
  return null;
}

function rvaToPtr(rvaStr) {
  const rva = parseInt(rvaStr, 16);
  return state.module.base.add(rva);
}

function hexToBytes(line) {
  const clean = line.replace(/\s+/g, "");
  if (!clean || clean.length % 2 !== 0) {
    return null;
  }
  const out = [];
  for (let i = 0; i < clean.length; i += 2) {
    out.push(parseInt(clean.substr(i, 2), 16));
  }
  return out;
}

function readPendingLines() {
  try {
    const f = new File(PENDING, "r");
    const text = String(f.readAll());
    f.close();
    return text
      .split("\n")
      .map(function (l) {
        return l.trim();
      })
      .filter(function (l) {
        return l.length > 0;
      });
  } catch (e) {
    return [];
  }
}

const OUTBOUND_OPCODES = [0x1e, 0xa0, 0x32, 0x45, 0xc0, 0xa1];

function isPlausibleOutboundOpcode(byte) {
  return OUTBOUND_OPCODES.indexOf(byte) >= 0;
}

function validateBufferOffset(msgObj, off) {
  if (off < 2 || off > 96) {
    return false;
  }
  try {
    const b0 = msgObj.add(off).readU8();
    return isPlausibleOutboundOpcode(b0);
  } catch (e) {
    return false;
  }
}

function scanBufferOffset(msgObj, opcodeByte) {
  const scanLen = 128;
  try {
    const raw = msgObj.readByteArray(scanLen);
    if (!raw) {
      return -1;
    }
    const view = new Uint8Array(raw);
    for (let i = 0; i < view.length - 4; i++) {
      if (view[i] === opcodeByte) {
        return i;
      }
    }
  } catch (e) {
    /* ignore */
  }
  return -1;
}

function tryCalibrateFromBuffer(msgObj) {
  const defaultOff =
    (state.addrs &&
      state.addrs.output_message &&
      state.addrs.output_message.buffer_offset) ||
    8;
  if (validateBufferOffset(msgObj, defaultOff)) {
    state.bufferOffset = defaultOff;
    if (state.addrs && state.addrs.output_message) {
      state.writePosOffset = state.addrs.output_message.write_pos_offset || 20;
      state.headerSize = state.addrs.output_message.header_size || 2;
    }
    log("calibrado bufferOffset=" + defaultOff + " (default validado)");
    saveState();
    return true;
  }

  const offC0 = scanBufferOffset(msgObj, 0xc0);
  const offA1 = scanBufferOffset(msgObj, 0xa1);
  const offPing = scanBufferOffset(msgObj, 0x1e);
  const off = offC0 >= 0 ? offC0 : offA1 >= 0 ? offA1 : offPing;
  if (off >= 0) {
    state.bufferOffset = off;
    if (state.addrs && state.addrs.output_message) {
      state.writePosOffset = state.addrs.output_message.write_pos_offset || 20;
      state.headerSize = state.addrs.output_message.header_size || 2;
    }
    log(
      "calibrado bufferOffset=" +
        off +
        " (escaneo opcode " +
        (offC0 >= 0 ? "0xC0" : offA1 >= 0 ? "0xA1" : "0x1E") +
        ")"
    );
    saveState();
    return true;
  }

  for (let off = 0; off <= 64; off += 1) {
    if (validateBufferOffset(msgObj, off)) {
      state.bufferOffset = off;
      log("calibrado bufferOffset=" + off + " (escaneo amplio)");
      saveState();
      return true;
    }
  }
  return false;
}

function captureSendContext(ctx) {
  const wasNull = !state.protocol || state.protocol.isNull();
  state.protocol = ptr(ctx.ecx);
  try {
    const msgRef = ctx.esp.add(4).readPointer();
    const msgObj = msgRef.readPointer();
    if (msgObj.isNull()) {
      return;
    }
    state.msgTemplate = msgObj.readByteArray(256);
    tryCalibrateFromBuffer(msgObj);
  } catch (e) {
    log("capture error: " + e);
  }
  if (wasNull && state.protocol && !state.protocol.isNull()) {
    log("Protocol* capturado (auto) — inject listo");
    state.waitingLogged = false;
    saveState();
  }
}

function buildMessageFromHex(lines) {
  if (!state.msgTemplate || !state.protocol || state.protocol.isNull()) {
    return null;
  }
  const allBytes = [];
  for (let i = 0; i < lines.length; i++) {
    const chunk = hexToBytes(lines[i]);
    if (!chunk) {
      log("hex inválido: " + lines[i]);
      return null;
    }
    for (let j = 0; j < chunk.length; j++) {
      allBytes.push(chunk[j]);
    }
  }
  if (allBytes.length === 0) {
    return null;
  }

  const msg = Memory.alloc(512);
  msg.writeByteArray(state.msgTemplate);

  const payloadStart = state.bufferOffset;
  const totalLen = state.headerSize + allBytes.length;
  if (payloadStart + allBytes.length > 500) {
    log("payload demasiado grande");
    return null;
  }

  msg.add(payloadStart - 2).writeU16(totalLen);
  for (let k = 0; k < allBytes.length; k++) {
    msg.add(payloadStart + k).writeU8(allBytes[k]);
  }
  try {
    msg.add(state.writePosOffset).writeU32(payloadStart + allBytes.length);
  } catch (e) {
    /* writePos opcional */
  }

  const sharedPtr = Memory.alloc(Process.pointerSize);
  sharedPtr.writePointer(msg);
  return sharedPtr;
}

function injectPendingLines(lines) {
  if (!state.sendFn) {
    return false;
  }
  if (!state.protocol || state.protocol.isNull()) {
    if (!state.waitingLogged) {
      log("esperando tráfico del juego (movel un paso o esperá ping)...");
      state.waitingLogged = true;
    }
    return false;
  }

  for (let i = 0; i < lines.length; i++) {
    const sharedPtr = buildMessageFromHex([lines[i]]);
    if (!sharedPtr) {
      return false;
    }
    try {
      state.sendFn(state.protocol, sharedPtr, 0);
      state.injectCount += 1;
      log("INJECT ok #" + state.injectCount + " → " + lines[i]);
    } catch (e) {
      log("INJECT falló: " + e);
      return false;
    }
  }
  saveState();
  state.lastInjectOk = true;
  return true;
}

function pollPending() {
  const lines = readPendingLines();
  const text = lines.join("\n");
  const pendingChanged = text && text !== state.lastPending;
  const canRetry = text && !state.lastInjectOk && state.protocol && !state.protocol.isNull();
  if (pendingChanged) {
    state.lastPending = text;
    state.lastInjectOk = false;
    log("inject_pending.hex (" + lines.length + " pkt):");
    lines.forEach(function (l) {
      log("  > " + l);
    });
  }
  if (text && (pendingChanged || canRetry)) {
    injectPendingLines(lines);
  }
  setTimeout(pollPending, POLL_MS);
}

function hookProtocolSend() {
  if (state.hooked || !state.addrs) {
    return;
  }
  const addr = rvaToPtr(state.addrs.rva.protocol_send);
  log("hook Protocol::send @ " + addr);

  Interceptor.attach(addr, {
    onEnter: function (args) {
      captureSendContext(this.context);
      if (!state.protocolLogged) {
        try {
          const msgRef = this.context.esp.add(4).readPointer();
          const msgObj = msgRef.readPointer();
          const off = state.bufferOffset;
          const b0 = msgObj.add(off).readU8();
          const b1 = msgObj.add(off + 1).readU8();
          log("primer send opcode=0x" + b0.toString(16) + " sub=0x" + b1.toString(16));
          state.protocolLogged = true;
        } catch (e) {
          /* ignore */
        }
      }
    },
  });

  state.sendFn = new NativeFunction(
    addr,
    "void",
    ["pointer", "pointer", "uint8"],
    "thiscall"
  );
  state.hooked = true;
}

function hookWs2ForDebug() {
  const names = ["WS2_32.dll", "ws2_32.dll"];
  for (let i = 0; i < names.length; i++) {
    const send = Module.findExportByName(names[i], "WSASend");
    if (send) {
      Interceptor.attach(send, {
        onEnter: function (args) {
          this.len = args[3].toInt32();
        },
        onLeave: function (_retval) {
          if (this.len > 0 && this.len < 64) {
            log("WSASend len=" + this.len);
          }
        },
      });
      log("debug WSASend activo");
      return;
    }
  }
}

function init() {
  state.module = findGameModule();
  if (!state.module) {
    log("ERROR: no encontré ramonia_gl.exe en el proceso Wine");
    return;
  }
  log("module " + state.module.name + " base=" + state.module.base);

  const scriptDir = globalThis.RAMONIA_TOOLS || ".";
  state.addrs = loadJson(scriptDir + "/" + ADDRS_FILE);
  if (!state.addrs) {
    state.addrs = {
      rva: { protocol_send: "0x19d740" },
      output_message: { buffer_offset: 8, write_pos_offset: 20, header_size: 2 },
    };
    log("usando RVAs por defecto (sin " + ADDRS_FILE + ")");
  }
  if (state.addrs.output_message) {
    state.bufferOffset = state.addrs.output_message.buffer_offset || 8;
    state.writePosOffset = state.addrs.output_message.write_pos_offset || 20;
    state.headerSize = state.addrs.output_message.header_size || 2;
  }

  const saved = loadJson(CALIBRATION);
  if (saved && saved.bufferOffset !== undefined) {
    state.bufferOffset = saved.bufferOffset;
    log("restaurado bufferOffset=" + state.bufferOffset + " desde " + CALIBRATION);
  }
  if (saved && saved.protocol && !ptr(saved.protocol).isNull()) {
    try {
      state.protocol = ptr(saved.protocol);
      log("restaurado Protocol* desde sesión previa (validá con un paso en juego)");
    } catch (e) {
      /* pointer inválido tras reinicio del cliente */
    }
  }

  log("records=" + RECORDS_DIR);
  log("pending=" + PENDING);
  hookProtocolSend();
  hookWs2ForDebug();
  pollPending();
  log("listo — worker ataca solo; movel un paso si el inject tarda en arrancar");
}

init();
