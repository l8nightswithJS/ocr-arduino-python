import { useEffect, useRef, useState } from 'react';
import io from 'socket.io-client';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:5175';

export default function App() {
  const [present, setPresent] = useState(false);
  const [status, setStatus] = useState('connecting…');
  const [barcode, setBarcode] = useState('');
  const [lastScanned, setLastScanned] = useState(null);
  const inputRef = useRef(null);

  // --- socket connection (with polling fallback) ---

  const socketRef = useRef(null);

  useEffect(() => {
    const sock = io(BACKEND, {
      transports: ['websocket', 'polling'], // <- allow fallback
      reconnectionAttempts: 8,
      reconnectionDelay: 500,
      timeout: 3000,
      path: '/socket.io',
      withCredentials: false,
    });
    socketRef.current = sock;

    const onConnect = () => setStatus('connected');
    const onPresence = (msg) => setPresent(!!msg.present);
    const onError = (err) => {
      console.warn('socket connect_error:', err?.message || err);
      setStatus('error');
    };

    sock.on('connect', onConnect);
    sock.on('presence', onPresence);
    sock.on('connect_error', onError);

    return () => {
      sock.off('connect', onConnect);
      sock.off('presence', onPresence);
      sock.off('connect_error', onError);
      sock.close();
    };
    // BACKEND is constant, so empty deps is fine
  }, []);

  // focus scanner box when part is present
  useEffect(() => {
    if (present && inputRef.current) inputRef.current.focus();
  }, [present]);

  async function startJob(code) {
    const res = await fetch(`${BACKEND}/api/start-job`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ barcode: code }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || 'start-job failed');
  }

  async function finishJob() {
    const res = await fetch(`${BACKEND}/api/finish-job`, { method: 'POST' });
    await res.json();
  }

  async function onSubmit(e) {
    e.preventDefault();
    const code = barcode.trim();
    if (!code) return;
    try {
      await startJob(code); // backend sets LEDs to WORK (amber)
      setLastScanned(code);
      setBarcode('');
      await finishJob(); // for now, immediately finish -> green if present
    } catch (err) {
      console.error(err);
      alert(`Start failed: ${err.message}`);
    }
  }

  const dotClass = present ? 'bg-green-500' : 'bg-blue-600';
  const caption = present
    ? 'Part detected — scan barcode'
    : 'Waiting for part…';

  return (
    <div className="min-h-screen flex items-center justify-center bg-neutral-900 text-white">
      <div className="w-[640px] p-6 rounded-2xl bg-neutral-800 shadow-xl space-y-4">
        <div className="flex items-center gap-3">
          <div className={`w-4 h-4 rounded-full ${dotClass} shadow`} />
          <div className="text-lg">
            {caption} <span className="text-neutral-400">({status})</span>
          </div>
        </div>

        <form onSubmit={onSubmit} className="flex gap-2">
          <input
            ref={inputRef}
            value={barcode}
            onChange={(e) => setBarcode(e.target.value)}
            placeholder={
              present ? 'Scan barcode…' : 'Insert part to enable scanning'
            }
            disabled={!present}
            className="flex-1 rounded-md px-3 py-2 text-black"
          />
          <button
            type="submit"
            disabled={!present || !barcode.trim()}
            className="px-4 py-2 rounded-md bg-emerald-600 disabled:bg-neutral-600"
          >
            Submit
          </button>
        </form>

        <div className="text-sm text-neutral-400">
          Last scanned: {lastScanned ? <b>{lastScanned}</b> : '—'}
        </div>
      </div>
    </div>
  );
}
