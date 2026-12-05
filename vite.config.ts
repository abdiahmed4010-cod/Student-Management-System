import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import fs from 'fs';
import path from 'path';
import {defineConfig, type Plugin} from 'vite';

const VIRTUAL_ARCHIVE_ID = 'virtual:alimaama-project-files';
const RESOLVED_VIRTUAL_ARCHIVE_ID = '\0' + VIRTUAL_ARCHIVE_ID;

const EXCLUDED_DIRS = new Set([
  'node_modules',
  'dist',
  'build',
  'coverage',
  '.git',
  '.aistudio',
  '.vite',
  '.cache',
  'tmp',
  'backups',
  'backend',
  '__pycache__',
  '.venv',
  'venv',
  'env',
  'staticfiles',
]);

const BINARY_EXTS = new Set(['.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.woff', '.woff2', '.ttf', '.eot', '.pdf', '.zip']);

function isSensitiveOrExcludedFile(relPath: string): boolean {
  const normalized = relPath.replace(/\\/g, '/');
  const baseName = path.posix.basename(normalized);
  const lower = normalized.toLowerCase();

  // Never include backend Python/Django source tree or backups
  if (
    normalized === 'backend' ||
    normalized.startsWith('backend/') ||
    normalized.includes('/backend/') ||
    normalized.startsWith('backend/backups') ||
    normalized.includes('/backups')
  ) {
    return true;
  }

  // Exclude any environment file
  if (baseName === '.env' || baseName.startsWith('.env')) return true;
  if (baseName === '.DS_Store' || baseName === 'bun.lock') return true;

  // Exclude all Python source, database dumps, SQLite files, logs, backups (.bak, .bak2, ...), temp files, archives
  if (
    lower.endsWith('.py') ||
    lower.endsWith('.pyc') ||
    lower.endsWith('.pyo') ||
    lower.endsWith('.pyd') ||
    lower.endsWith('.sql') ||
    lower.endsWith('.sqlite') ||
    lower.endsWith('.sqlite3') ||
    lower.endsWith('.sqlite3-journal') ||
    lower.endsWith('.db') ||
    /\.bak\d*$/i.test(lower) ||
    lower.endsWith('.orig') ||
    lower.endsWith('.rej') ||
    lower.endsWith('.swp') ||
    lower.endsWith('.log') ||
    lower.endsWith('.tmp') ||
    lower.endsWith('.zip') ||
    lower.endsWith('.tar') ||
    lower.endsWith('.gz') ||
    lower.endsWith('.7z') ||
    lower.endsWith('.rar')
  ) {
    return true;
  }

  // Exclude certificate and secret key files
  if (
    lower.endsWith('.pem') ||
    lower.endsWith('.key') ||
    lower.endsWith('.p12') ||
    lower.endsWith('.pfx') ||
    lower.endsWith('.crt') ||
    lower.endsWith('.jks')
  ) {
    return true;
  }

  if (lower.includes('firebase-applet-config') || lower.includes('service-account') || lower.includes('credentials')) return true;
  if (normalized === 'public/assets/aistudio/Image_7_783225c4.markdown' || lower.endsWith('image_7_783225c4.markdown')) return true;
  return false;
}

function collectProjectArchiveFiles(rootDir: string) {
  const textFiles: Record<string, string> = {};
  const binaryAssetUrls: Array<{archivePath: string; fetchUrl: string}> = [];

  function walk(currentDir: string) {
    const entries = fs.readdirSync(currentDir, {withFileTypes: true});
    entries.sort((a, b) => a.name.localeCompare(b.name));

    for (const entry of entries) {
      const fullPath = path.join(currentDir, entry.name);
      const relPath = path.relative(rootDir, fullPath).replace(/\\/g, '/');

      if (entry.isDirectory()) {
        if (EXCLUDED_DIRS.has(entry.name) || isSensitiveOrExcludedFile(relPath)) continue;
        walk(fullPath);
      } else if (entry.isFile()) {
        if (isSensitiveOrExcludedFile(relPath)) continue;
        const ext = path.extname(entry.name).toLowerCase();
        if (BINARY_EXTS.has(ext)) {
          if (relPath.startsWith('public/')) {
            binaryAssetUrls.push({
              archivePath: relPath,
              fetchUrl: '/' + relPath.slice('public/'.length),
            });
          }
        } else {
          textFiles[relPath] = fs.readFileSync(fullPath, 'utf8');
        }
      }
    }
  }

  walk(rootDir);
  return {
    generatedAt: new Date().toISOString(),
    textFiles,
    binaryAssetUrls,
  };
}

function alimaamaProjectZipPlugin(): Plugin {
  const rootDir = path.resolve(__dirname);
  const isArchiveAllowed = process.env.ENABLE_PROJECT_ARCHIVE_DOWNLOAD === 'true';

  return {
    name: 'alimaama-project-zip-plugin',
    apply: 'serve', // Strictly restricted to local dev server; NEVER included in production builds
    resolveId(id) {
      if (id === VIRTUAL_ARCHIVE_ID) {
        return RESOLVED_VIRTUAL_ARCHIVE_ID;
      }
    },
    load(id) {
      if (id === RESOLVED_VIRTUAL_ARCHIVE_ID) {
        if (!isArchiveAllowed) {
          return 'export default { generatedAt: "", textFiles: {}, binaryAssetUrls: [] };';
        }
        const payload = collectProjectArchiveFiles(rootDir);
        return `export default ${JSON.stringify(payload)};`;
      }
    },
    configureServer(server) {
      server.middlewares.use('/AL-IMAAMA-Complete-Project.zip', (_req, res) => {
        // Disabled by default to protect institutional files and database records
        if (process.env.ENABLE_PROJECT_ARCHIVE_DOWNLOAD !== 'true') {
          res.statusCode = 404;
          res.setHeader('Content-Type', 'application/json; charset=utf-8');
          res.end(JSON.stringify({ error: 'Archive export endpoint is disabled.' }));
          return;
        }
        res.setHeader('Content-Type', 'application/zip');
        res.setHeader('Content-Disposition', 'attachment; filename="AL-IMAAMA-Complete-Project.zip"');
        res.setHeader('Cache-Control', 'no-store');
        res.end();
      });

      server.middlewares.use('/__api/project-archive-files.json', (_req, res) => {
        // Disabled by default to protect institutional files and database records
        if (process.env.ENABLE_PROJECT_ARCHIVE_DOWNLOAD !== 'true') {
          res.statusCode = 404;
          res.setHeader('Content-Type', 'application/json; charset=utf-8');
          res.end(JSON.stringify({ error: 'Archive export endpoint is disabled.' }));
          return;
        }

        try {
          const payload = collectProjectArchiveFiles(rootDir);
          res.statusCode = 200;
          res.setHeader('Content-Type', 'application/json; charset=utf-8');
          res.setHeader('Cache-Control', 'no-store');
          res.end(JSON.stringify(payload));
        } catch (err) {
          res.statusCode = 500;
          res.setHeader('Content-Type', 'application/json; charset=utf-8');
          res.end(JSON.stringify({error: err instanceof Error ? err.message : 'Failed to package project files'}));
        }
      });
    },
  };
}

function isForbiddenDistArtifact(relPath: string): boolean {
  const normalized = relPath.replace(/\\/g, '/');
  const lower = normalized.toLowerCase();
  if (lower.includes('al-imaama-complete-project') || lower.includes('alimaama-project-files')) {
    return true;
  }
  return isSensitiveOrExcludedFile(normalized);
}

function alimaamaProductionDistSanitizerPlugin(): Plugin {
  const distDir = path.resolve(__dirname, 'dist');

  function pruneDist(dir: string) {
    if (!fs.existsSync(dir)) return;
    for (const entry of fs.readdirSync(dir, {withFileTypes: true})) {
      const fullPath = path.join(dir, entry.name);
      const relPath = path.relative(distDir, fullPath).replace(/\\/g, '/');
      if (entry.isDirectory()) {
        pruneDist(fullPath);
      } else if (entry.isFile() && isForbiddenDistArtifact(relPath)) {
        fs.rmSync(fullPath, {force: true});
      }
    }
  }

  return {
    name: 'alimaama-production-dist-sanitizer',
    closeBundle() {
      pruneDist(distDir);
    },
    configurePreviewServer(server) {
      server.middlewares.use((req, res, next) => {
        const rawUrl = (req.url || '').split('?')[0];
        let decodedPath = rawUrl;
        try {
          decodedPath = decodeURIComponent(rawUrl);
        } catch {
          // keep rawUrl
        }
        const normalized = decodedPath.replace(/^\/+/, '');
        if (
          normalized.toLowerCase() === 'al-imaama-complete-project.zip' ||
          normalized.toLowerCase() === '__api/project-archive-files.json' ||
          isForbiddenDistArtifact(normalized)
        ) {
          res.statusCode = 404;
          res.setHeader('Content-Type', 'application/json; charset=utf-8');
          res.setHeader('Cache-Control', 'no-store');
          res.end(JSON.stringify({error: 'Not found.'}));
          return;
        }
        next();
      });
    },
  };
}

export default defineConfig(() => {
  const apiProxyTarget = process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000';

  return {
    plugins: [react(), tailwindcss(), alimaamaProjectZipPlugin(), alimaamaProductionDistSanitizerPlugin()],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, '.'),
      },
    },
    server: {
      // HMR is disabled in AI Studio via DISABLE_HMR env var.
      // Do not modify—file watching is disabled to prevent flickering during agent edits.
      hmr: process.env.DISABLE_HMR !== 'true',
      // Disable file watching when DISABLE_HMR is true to save CPU during agent edits.
      watch: process.env.DISABLE_HMR === 'true' ? null : {},
      // The frontend and Django development servers use different ports. Keep
      // browser requests same-origin and forward the API path to Django.
      proxy: {
        '/api/v1': {
          target: apiProxyTarget,
          changeOrigin: true,
        },
      },
    },
  };
});

