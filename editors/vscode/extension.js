'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { Client } = require('./client');

const projects = new Map();
const selector = { language: 'oil', scheme: 'file' };
const keywordNames = [
    'fn private let const needs record enum model use borrow if else match try some none ok err true false',
    'for in while fold with break continue range defer run and_then recover array_get array_set array_with',
    'unit bool bytes slice option result u8 u16 u32 u64 i8 i16 i32 i64'
].join(' ');
let vscode, builtins;
const uri = doc => ({ uri: doc.uri.toString() });
const versioned = doc => ({ ...uri(doc), version: doc.version });
const range = ({ start, end }) => new vscode.Range(start.line, start.character, end.line, end.character);
const location = hit => new vscode.Location(vscode.Uri.parse(hit.uri), range(hit.range));
const effects = names => names.length ? ` needs { ${names.join(', ')} }` : '';

function completion(name, kind, detail) {
    const item = new vscode.CompletionItem(name, kind);
    item.detail = detail;
    return item;
}

function inventory(checkout) {
    const file = path.join(checkout, 'bootstrap/agent/builtins.json');
    const data = JSON.parse(fs.readFileSync(file, 'utf8'));
    const kinds = vscode.CompletionItemKind;
    return [
        ...keywordNames.split(' ').map(name => completion(name, kinds.Keyword, 'Oil')),
        ...data.capabilities.map(name => completion(name, kinds.EnumMember, 'Oil capability')),
        ...data.builtins.map(b => completion(b.name, kinds.Function,
            `${b.name}(${b.args.join(', ')}) -> ${b.returns}${effects(b.needs)}`))
    ];
}

function verifySeed(checkout) {
    const target = process.platform + '-' + process.arch;
    if (!['linux-x64', 'linux-arm64'].includes(target)) throw new Error('oprojls needs Linux x64 or ARM64.');
    const compiler = 'seeds/oil-' + target;
    const root = path.join(checkout, 'bootstrap');
    const digest = createHash('sha256').update(fs.readFileSync(path.join(root, compiler))).digest('hex');
    const hashes = fs.readFileSync(path.join(root, 'SHA256SUMS'), 'utf8').split('\n');
    if (!hashes.includes(digest + '  ' + compiler)) throw new Error(compiler + ' does not match bootstrap/SHA256SUMS.');
}

class Project {
    constructor(checkout, root, files, build) {
        this.root = root;
        this.files = files;
        this.build = build;
        this.changed = new Set();
        this.revision = 0;
        this.diagnostics = vscode.languages.createDiagnosticCollection();
        const args = [root, '--checked'];
        if (build) args.push('--image', build.image, '--map', build.map);
        this.client = new Client(path.join(checkout, 'bootstrap/tools/oprojls/oprojls'), args,
            (method, params) => this.receive(method, params), error => this.fail(error.message));
        this.ready = this.client.request('initialize', {
            capabilities: { general: { positionEncodings: ['utf-16'] } }
        }).then(() => {
            if (this.closed) return;
            this.client.send('initialized', {});
            this.started = true;
            for (const doc of vscode.workspace.textDocuments) {
                if (project(doc) === this) this.open(doc);
            }
            return this.index();
        }).catch(error => this.fail(error.message));
    }

    receive(method, params) {
        if (this.closed) return;
        if (method === 'window/logMessage') return this.fail(params.message);
        if (method !== 'textDocument/publishDiagnostics') return;
        const target = vscode.Uri.parse(params.uri);
        const doc = vscode.workspace.textDocuments.find(d => d.uri.fsPath === target.fsPath);
        if (params.version !== undefined && doc?.version !== params.version) return;
        this.diagnostics.set(target, params.diagnostics.map(row => {
            const diagnostic = new vscode.Diagnostic(range(row.range), row.message, vscode.DiagnosticSeverity.Error);
            diagnostic.code = row.code;
            diagnostic.source = row.source;
            return diagnostic;
        }));
    }

    fail(message) {
        if (this.closed) return;
        this.stop();
        const hint = message.includes('stale_snapshot') || message.includes('lock')
            ? ' Restore or review and update Oil.lock, then run Oil: Restart Language Server.' : '';
        vscode.window.showWarningMessage(`Oil (${this.root}) stopped. ${message}.${hint}`);
    }

    open(doc) {
        if (!this.started || this.closed) return;
        this.revision++;
        this.client.send('textDocument/didOpen', {
            textDocument: { ...versioned(doc), languageId: 'oil', text: doc.getText() }
        });
        if (!this.state || doc.isDirty) this.scheduleIndex();
    }

    change(doc) {
        if (!this.started || this.closed) return;
        this.changed.add(doc);
        this.revision++;
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.flush(), 150);
        this.scheduleIndex();
    }

    flush() {
        clearTimeout(this.timer);
        for (const doc of this.changed) {
            this.client.send('textDocument/didChange', {
                textDocument: versioned(doc), contentChanges: [{ text: doc.getText() }]
            });
        }
        this.changed.clear();
    }

    close(doc) {
        if (!this.started || this.closed) return;
        this.changed.delete(doc);
        this.revision++;
        this.client.send('textDocument/didClose', { textDocument: uri(doc) });
        this.index();
    }

    async ask(method, params) {
        if (this.closed) return;
        this.flush();
        const revision = this.revision;
        try {
            const result = await this.client.request(method, params);
            if (!this.closed && revision === this.revision) return result;
        } catch (error) {
            if (error.message === 'stale_snapshot') this.fail(error.message);
            else if (method === 'oil/address') throw error;
            else if (!['check_failed', 'stale_version'].includes(error.message) && !this.indexWarning && !this.closed) {
                this.indexWarning = true;
                vscode.window.showWarningMessage('Oil project index unavailable. ' + error.message);
            }
        }
    }

    scheduleIndex() {
        clearTimeout(this.refresh);
        this.refresh = setTimeout(() => this.index(), 750);
    }

    async index() {
        clearTimeout(this.refresh);
        // Retain the last accepted names while a partial identifier fails to
        // check. Only completion hints use this cache, never navigation.
        const state = await this.ask('oil/state');
        if (state) this.state = state;
    }

    completions(doc) {
        if (this.closed || !this.state) return [];
        const kinds = vscode.CompletionItemKind;
        const byKind = { function: kinds.Function, record: kinds.Struct, enum: kinds.Enum };
        const file = path.relative(this.root, doc.uri.fsPath);
        return this.state.declarations
            .filter(d => !d.signature.startsWith('private ') || this.state.files[d.file].path === file)
            .map(d => completion(d.name, byKind[d.kind] ?? kinds.Constant, d.signature + effects(d.effects)));
    }

    stop() {
        if (this.closed) return;
        this.closed = true;
        clearTimeout(this.timer);
        clearTimeout(this.refresh);
        this.diagnostics.dispose();
        return this.client.stop();
    }
}

function project(doc) {
    if (doc?.languageId !== 'oil' || doc.uri.scheme !== 'file') return;
    const session = projects.get(vscode.workspace.getWorkspaceFolder(doc.uri)?.uri.fsPath);
    if (session?.files.has(doc.uri.fsPath)) return session;
}

async function navigate(method, doc, position, token, context) {
    const session = project(doc);
    if (!session) return;
    const textDocument = versioned(doc);
    await session.ready;
    if (token.isCancellationRequested || doc.version !== textDocument.version) return;
    const { line, character } = position;
    const result = await session.ask('textDocument/' + method, { textDocument, position: { line, character }, context });
    if (!result || token.isCancellationRequested) return;
    if (method === 'references') return result.map(location);
    if (method === 'definition') return location(result);
    return new vscode.Hover(new vscode.MarkdownString().appendCodeblock(result.contents.value, 'oil'));
}

async function address() {
    const session = project(vscode.window.activeTextEditor?.document);
    if (!session || session.closed) return vscode.window.showWarningMessage('Open a locked Oil source first.');
    if (!session.build) return vscode.window.showWarningMessage('Set oil.build in User Settings first.');
    const address = await vscode.window.showInputBox({ prompt: 'Oil program counter in hexadecimal (0x…) or decimal' });
    if (!address) return;
    await session.ready;
    const { imageSha256, buildSnapshot } = session.build;
    try {
        const hit = await session.ask('oil/address', { address: address.trim(), imageSha256, buildSnapshot });
        if (!hit) return;
        if (!hit.location) return vscode.window.showInformationMessage('No Oil code at this address.');
        const target = location(hit.location);
        await vscode.window.showTextDocument(target.uri, { selection: target.range });
    } catch (error) {
        vscode.window.showErrorMessage('Oil address lookup failed. ' + error.message);
    }
}

function restart() {
    deactivate();
    const config = vscode.workspace.getConfiguration('oil');
    const checkout = config.get('checkout') || path.resolve(fs.realpathSync(__dirname), '../..');
    let build = config.get('build');
    builtins = [];
    if (!vscode.workspace.isTrusted) return;
    try {
        if (!path.isAbsolute(checkout)) throw new Error('Set oil.checkout to an absolute path.');
        builtins = inventory(checkout);
        if (build && (![build.image, build.map].every(p => typeof p === 'string' && path.isAbsolute(p)) ||
            ![build.imageSha256, build.buildSnapshot].every(s => /^[0-9a-f]{64}$/.test(s)))) {
            vscode.window.showWarningMessage('Ignoring oil.build. Set both absolute paths and digests or clear it.');
            build = null;
        }
        for (const folder of vscode.workspace.workspaceFolders || []) {
            const root = folder.uri.fsPath;
            const lock = path.join(root, 'Oil.lock');
            if (folder.uri.scheme !== 'file' || !fs.existsSync(lock)) continue;
            if (!projects.size) verifySeed(checkout);
            // Only send drafts listed in this folder's lock. The server verifies
            // the manifest, file paths and digests before accepting initialize.
            const files = new Set();
            for (const line of fs.readFileSync(lock, 'utf8').split('\n')) {
                const match = /^[0-9a-f]{64}  (.+\.oil)$/.exec(line);
                if (match) files.add(path.join(root, match[1]));
            }
            projects.set(root, new Project(checkout, root, files, build));
        }
    } catch (error) {
        vscode.window.showErrorMessage('Oil setup failed. ' + error.message);
    }
}

function activate(context, api = require('vscode')) {
    vscode = api;
    const { workspace, languages, commands } = api;
    const watcher = workspace.createFileSystemWatcher('**/{Oil.pack,Oil.lock,*.oil}');
    const changed = type => file => {
        const session = projects.get(workspace.getWorkspaceFolder(file)?.uri.fsPath);
        if (!session?.started || session.closed) return;
        if (session.files.has(file.fsPath) || path.dirname(file.fsPath) === session.root) {
            session.client.send('workspace/didChangeWatchedFiles', { changes: [{ uri: file.toString(), type }] });
        }
    };
    context.subscriptions.push(
        watcher, watcher.onDidCreate(changed(1)), watcher.onDidChange(changed(2)), watcher.onDidDelete(changed(3)),
        commands.registerCommand('oil.restart', restart),
        commands.registerCommand('oil.address', address),
        workspace.onDidChangeWorkspaceFolders(restart),
        workspace.onDidChangeConfiguration(e => { if (e.affectsConfiguration('oil')) restart(); }),
        workspace.onDidOpenTextDocument(doc => project(doc)?.open(doc)),
        workspace.onDidChangeTextDocument(e => { if (e.contentChanges.length) project(e.document)?.change(e.document); }),
        workspace.onDidCloseTextDocument(doc => project(doc)?.close(doc)),
        workspace.onDidSaveTextDocument(doc => {
            const session = project(doc);
            if (!session?.started || session.closed) return;
            session.flush();
            session.client.send('textDocument/didSave', { textDocument: uri(doc) });
        }),
        languages.registerDefinitionProvider(selector, {
            provideDefinition: (doc, pos, token) => navigate('definition', doc, pos, token)
        }),
        languages.registerReferenceProvider(selector, {
            provideReferences: (doc, pos, context, token) => navigate('references', doc, pos, token, context)
        }),
        languages.registerHoverProvider(selector, {
            provideHover: (doc, pos, token) => navigate('hover', doc, pos, token)
        }),
        languages.registerCompletionItemProvider(selector, {
            async provideCompletionItems(doc) {
                const session = project(doc);
                await session?.ready;
                return builtins.concat(session?.completions(doc) || []);
            }
        })
    );
    restart();
}

function deactivate() {
    const stopping = [...projects.values()].map(session => session.stop());
    projects.clear();
    return Promise.all(stopping);
}

module.exports = { activate, deactivate };
