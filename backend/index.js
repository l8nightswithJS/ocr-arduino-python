// backend/index.js  (CommonJS full replacement)
// - Uses camera indices 0 and 1 at 640x480 (adjust if you later change your pairing)
// - Spawns capture.py (sequential dual-cam) then ocr_vision.py (Google Vision)
// - Logs scans to backend/jobs/scans.json and scans.csv
// - Talks to Arduino over serial (JSON line protocol) and drives LEDs
// - Emits Socket.IO events: 'presence', 'lrm', 'status', 'row'

const express = require('express');
const http = require('http');
const { Server } = require('socket.io');
const { SerialPort } = require('serialport');
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');

const PORT = process.env.PORT || 5175;
const COM = process.env.ARDUINO_COM || 'COM5'; // change if your Nano is on a different port
const BAUD = 115200;
const PYTHON = process.env.PYTHON || 'python'; // or set to .\\.venv\\Scripts\\python.exe for this shell

const JOBS_ROOT = path.join(process.cwd(), 'backend', 'jobs');
const TABLE_JSON = path.join(JOBS_ROOT, 'scans.json');
const TABLE_CSV = path.join(JOBS_ROOT, 'scans.csv');

fs.mkdirSync(JOBS_ROOT, { recursive: true });
let table = fs.existsSync(TABLE_JSON)
  ? JSON.parse(fs.readFileSync(TABLE_JSON, 'utf8'))
  : [];

// --- newline-delimited JSON line reader for serial ---
function createLineReader(onLine) {
  let buf = '';
  return (chunk) => {
    buf += chunk.toString();
    let idx;
    while ((idx = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, idx).trim();
      buf = buf.slice(idx + 1);
      if (line) onLine(line);
    }
  };
}

const app = express();
app.use(express.json());

const server = http.createServer(app);
const io = new Server(server, { path: '/socket.io', cors: { origin: '*' } });

// ---- Arduino serial ----
const port = new SerialPort({ path: COM, baudRate: BAUD });
let present = false;
let currentLRM = null;

function sendLed(which, on) {
  const line = JSON.stringify({ cmd: 'led', which, on: !!on }) + '\n';
  port.write(line);
}

const onSerialLine = createLineReader((line) => {
  let msg = null;
  try {
    msg = JSON.parse(line);
  } catch {
    return;
  }

  if (msg.evt === 'presence') {
    present = !!msg.value;
    io.emit('presence', { present });

    // UX cue: blue when absent (ready), green when present (at station)
    if (present) {
      sendLed('ready', false);
      sendLed('complete', true);
    } else {
      sendLed('complete', false);
      sendLed('ready', true);
    }
  }

  if (msg.evt === 'lrm' && typeof msg.value === 'string') {
    currentLRM = msg.value;
    io.emit('lrm', currentLRM);
  }
});

port.on('data', onSerialLine);
port.on('open', () => console.log(`Serial opened: ${COM} @ ${BAUD}`));
port.on('error', (e) => console.error('Serial error:', e.message));

// ---- Helpers ----
function isUnique(lrm) {
  return !table.some((r) => r.LRM === lrm);
}
function appendRow(row) {
  table.push(row);
  fs.writeFileSync(TABLE_JSON, JSON.stringify(table, null, 2));
  if (!fs.existsSync(TABLE_CSV))
    fs.writeFileSync(TABLE_CSV, 'LRM,Top Plate,PCB,ts\r\n');
  fs.appendFileSync(
    TABLE_CSV,
    `${row.LRM},${row.TopPlate},${row.PCB},${row.ts}\r\n`,
  );
}

// ---- API: start a job ----
app.post('/api/start-job', async (req, res) => {
  try {
    const { barcode } = req.body || {};
    if (!present)
      return res.status(409).json({ ok: false, error: 'no_part_present' });
    if (!barcode)
      return res.status(400).json({ ok: false, error: 'missing_barcode' });
    if (!isUnique(barcode))
      return res.status(409).json({ ok: false, error: 'duplicate_barcode' });

    currentLRM = barcode;
    sendLed('error', false);
    sendLed('work', true); // amber while processing
    io.emit('status', { state: 'work', lrm: barcode });

    const ts = Date.now();
    const jobDir = path.join(JOBS_ROOT, `job_${ts}`);

    // Capture with indices 0 (A) and 1 (B) at 640x480 (stable, fast)
    const capArgs = ['backend/capture.py', jobDir, '0', '1', '640', '480'];
    const cap = spawn(PYTHON, capArgs, { env: process.env });

    let capOut = '',
      capErr = '';
    cap.stdout.on('data', (d) => (capOut += d.toString()));
    cap.stderr.on('data', (d) => {
      capErr += d.toString();
      io.emit('stderr', d.toString());
    });

    cap.on('close', (code) => {
      if (code !== 0) {
        sendLed('work', false);
        sendLed('error', true);
        io.emit('status', {
          state: 'error',
          error: `capture exit ${code}`,
          stderr: capErr,
        });
        return res
          .status(500)
          .json({ ok: false, error: `capture exit ${code}` });
      }

      let capJson;
      try {
        capJson = JSON.parse(capOut);
      } catch (e) {
        sendLed('work', false);
        sendLed('error', true);
        io.emit('status', { state: 'error', error: 'capture JSON parse' });
        return res.status(500).json({ ok: false, error: 'capture JSON parse' });
      }
      if (!capJson.ok) {
        sendLed('work', false);
        sendLed('error', true);
        io.emit('status', {
          state: 'error',
          error: capJson.error || 'capture failed',
        });
        return res
          .status(500)
          .json({ ok: false, error: capJson.error || 'capture failed' });
      }

      // OCR with your ocr_vision.py; min confidence 0.80; pass both image paths
      const ocrArgs = [
        'backend/ocr_vision.py',
        capJson.A,
        capJson.B,
        '--min_conf',
        '0.80',
      ];
      const ocr = spawn(PYTHON, ocrArgs, { env: process.env });

      let ocrOut = '',
        ocrErr = '';
      ocr.stdout.on('data', (d) => (ocrOut += d.toString()));
      ocr.stderr.on('data', (d) => {
        ocrErr += d.toString();
        io.emit('stderr', d.toString());
      });

      ocr.on('close', (c) => {
        if (c !== 0) {
          sendLed('work', false);
          sendLed('error', true);
          io.emit('status', {
            state: 'error',
            error: `ocr exit ${c}`,
            stderr: ocrErr,
          });
          return res.status(500).json({ ok: false, error: `ocr exit ${c}` });
        }
        let r;
        try {
          r = JSON.parse(ocrOut);
        } catch (e) {
          sendLed('work', false);
          sendLed('error', true);
          io.emit('status', { state: 'error', error: 'ocr JSON parse' });
          return res.status(500).json({ ok: false, error: 'ocr JSON parse' });
        }
        if (!r.ok) {
          sendLed('work', false);
          sendLed('error', true);
          io.emit('status', { state: 'error', error: r.status || 'low_conf' });
          return res
            .status(422)
            .json({ ok: false, error: r.status || 'low_conf' });
        }

        const row = {
          LRM: currentLRM,
          TopPlate: r.B?.value || '',
          PCB: r.A?.value || '',
          ts: new Date().toISOString(),
        };
        appendRow(row);
        io.emit('row', row);

        sendLed('work', false);
        sendLed('complete', true); // green
        io.emit('status', { state: 'complete', lrm: currentLRM });
        return res.json({ ok: true, row });
      });
    });
  } catch (err) {
    sendLed('work', false);
    sendLed('error', true);
    io.emit('status', { state: 'error', error: String(err) });
    return res.status(500).json({ ok: false, error: String(err) });
  }
});

// ---- API: finish-job (placeholder for your UI flow) ----
app.post('/api/finish-job', (req, res) => res.json({ ok: true }));

// ---- API: table (frontend display) ----
app.get('/api/table', (req, res) => res.json(table));

server.listen(PORT, () => {
  console.log(`Backend on :${PORT}`);
  console.log(`Serial: ${COM} @ ${BAUD}`);
});
