// Runs backend (Python) commands from the repo root on any OS, using backend/.venv.
//   node tools/py.mjs install | dev | test | lint
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const BACKEND = join(dirname(fileURLToPath(import.meta.url)), '..', 'backend');
const VENV_PY = process.platform === 'win32' ? join(BACKEND, '.venv', 'Scripts', 'python.exe') : join(BACKEND, '.venv', 'bin', 'python');
const SYSTEM_PY = process.env.PYTHON ?? (process.platform === 'win32' ? 'python' : 'python3');

const run = (cmd, args) => {
  const r = spawnSync(cmd, args, { cwd: BACKEND, stdio: 'inherit' });
  if (r.error) {
    console.error(r.error.message);
    process.exit(1);
  }
  if (r.status !== 0) process.exit(r.status ?? 1);
};

const needVenv = () => {
  if (!existsSync(VENV_PY)) {
    console.error('backend/.venv not found: run `npm run backend:install` first.');
    process.exit(1);
  }
};

const [task, ...rest] = process.argv.slice(2);
switch (task) {
  case 'install':
    if (!existsSync(VENV_PY)) run(SYSTEM_PY, ['-m', 'venv', '.venv']);
    run(VENV_PY, ['-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '-r', 'requirements-dev.txt']);
    console.log('backend dependencies installed');
    break;
  case 'dev':
    needVenv();
    run(VENV_PY, ['-m', 'uvicorn', 'app.main:app', '--reload', '--port', process.env.PORT ?? '8000', ...rest]);
    break;
  case 'test':
    needVenv();
    run(VENV_PY, ['-m', 'pytest', ...rest]);
    break;
  case 'lint':
    needVenv();
    run(VENV_PY, ['-m', 'ruff', 'check', '.', ...rest]);
    run(VENV_PY, ['-m', 'ruff', 'format', '--check', '.']);
    break;
  default:
    console.error('usage: node tools/py.mjs install | dev | test | lint');
    process.exit(1);
}
