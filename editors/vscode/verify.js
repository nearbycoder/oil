'use strict';

// The host stands in for the VS Code API. All RPC, indexing, checking and
// address resolution go through the same child process as in the editor.
const assert = require('node:assert/strict');
const { execFileSync, spawn } = require('node:child_process');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { fileURLToPath, pathToFileURL } = require('node:url');
const { setTimeout: delay } = require('node:timers/promises');
const { activate, deactivate } = require('./extension');

const work = process.argv[2];
const tiles = path.join(work, 'tiles');
const counter = path.join(work, 'counter 🌱');
const image = path.join(work, 'app');
const map = path.join(work, 'map');
const reader = (...args) => execFileSync(path.join(work, 'oaddr'), args, { cwd: tiles, encoding: 'utf8' }).trim();
const build = {
    image, map,
    imageSha256: createHash('sha256').update(fs.readFileSync(image)).digest('hex'),
    buildSnapshot: reader('--image', image, '--snapshot', '--source', 'src/left.oil',
        '--source', 'src/right.oil', '--source', 'src/main.oil', map)
};
const pc = reader('--lines', map).split('\n').find(line => line.includes('\tmain\t')).split('\t')[0];
const events = {}, providers = {}, commands = {};
const warnings = [], errors = [], info = [], opened = [], diagnostics = new Map();
const started = [], stopped = [];
const uri = fsPath => ({ fsPath, scheme: 'file', toString: () => pathToFileURL(fsPath).href });
const file = (root, name) => {
    const filename = path.join(root, name);
    const text = fs.readFileSync(filename, 'utf8');
    return { uri: uri(filename), languageId: 'oil', version: 1, text, getText() { return this.text; } };
};
const main = file(counter, 'src/main.oil');
const stock = file(counter, 'vendor/stock/order.oil');
const tile = file(tiles, 'src/main.oil');
const left = file(tiles, 'src/left.oil');
const bind = key => callback => { events[key] = callback; };
const register = (_, provider) => Object.assign(providers, provider);
const workspace = {
    isTrusted: true,
    textDocuments: [main, tile, left],
    workspaceFolders: [counter, tiles].map(root => ({ uri: uri(root) })),
    getWorkspaceFolder: file => workspace.workspaceFolders.find(f => file.fsPath.startsWith(f.uri.fsPath + '/')),
    getConfiguration: () => ({ get: key => key === 'build' ? build : '' }),
    createFileSystemWatcher: () => ({ onDidChange: bind('watch'), onDidCreate: bind('create'), onDidDelete: bind('delete') }),
    onDidOpenTextDocument: bind('open'), onDidChangeTextDocument: bind('change'),
    onDidCloseTextDocument: bind('close'), onDidSaveTextDocument: bind('save'),
    onDidChangeConfiguration: bind('config'), onDidChangeWorkspaceFolders: bind('folders')
};
let input;
const api = {
    workspace,
    languages: {
        registerCompletionItemProvider: register, registerHoverProvider: register,
        registerDefinitionProvider: register, registerReferenceProvider: register, registerRenameProvider: register,
        createDiagnosticCollection: () => ({
            set: (target, rows) => diagnostics.set(target.fsPath, rows),
            dispose() {}
        })
    },
    debug: {
        registerDebugConfigurationProvider: register, registerDebugAdapterDescriptorFactory: register,
        onDidStartDebugSession: bind('debugStart'), onDidTerminateDebugSession: bind('debugEnd'),
        startDebugging: (folder, config) => started.push({ folder, config }),
        stopDebugging: session => stopped.push(session)
    },
    commands: { registerCommand: (name, callback) => { commands[name] = callback; } },
    window: {
        activeTextEditor: { document: tile },
        showInputBox: () => input,
        showTextDocument: (target, options) => opened.push({ target, options }),
        showWarningMessage: message => warnings.push(message),
        showErrorMessage: message => errors.push(message),
        showInformationMessage: message => info.push(message)
    },
    Uri: { parse: url => uri(fileURLToPath(url)) },
    Range: class { constructor(...coords) { this.coords = coords; } },
    Location: class { constructor(uri, range) { Object.assign(this, { uri, range }); } },
    DiagnosticSeverity: { Error: 0 },
    Diagnostic: class { constructor(range, message) { Object.assign(this, { range, message }); } },
    CompletionItemKind: { Function: 2, Keyword: 13, Enum: 12, Struct: 21, EnumMember: 19, Constant: 20 },
    CompletionItem: class { constructor(label, kind) { Object.assign(this, { label, kind }); } },
    CompletionList: class { constructor(items, isIncomplete) { Object.assign(this, { items, isIncomplete }); } },
    WorkspaceEdit: class {
        edits = [];
        replace(uri, range, newText) { this.edits.push({ uri, range, newText }); }
    },
    DebugAdapterExecutable: class {
        constructor(command, args, options) { Object.assign(this, { command, args, options }); }
    },
    Hover: class { constructor(contents) { this.contents = contents; } },
    MarkdownString: class { appendCodeblock(code) { return code; } }
};
function type(doc, text) {
    doc.text = text;
    doc.version++;
    events.change({ document: doc, contentChanges: [{ text }] });
}
async function until(condition) {
    for (let n = 0; n < 500; n++) {
        if (await condition()) return;
        await delay(10);
    }
    assert.fail('Timed out waiting for ' + condition);
}
async function completions(doc, position) {
    const result = await providers.provideCompletionItems(doc, position, {});
    if (Array.isArray(result)) return result;
    assert(result.isIncomplete);
    return result.items;
}

async function debugTiles(descriptor) {
    const child = spawn(descriptor.command, descriptor.args, descriptor.options);
    let seq = 0, buffer = Buffer.alloc(0), stderr = '', output = '', stack, code;
    child.stderr.setEncoding('utf8').on('data', data => { stderr += data; });
    const send = (command, args = {}) => {
        const msg = JSON.stringify({ type: 'request', seq: ++seq, command, arguments: args });
        child.stdin.write('Content-Length: ' + Buffer.byteLength(msg) + '\r\n\r\n' + msg);
    };
    const response = msg => {
        if (msg.type === 'response') assert(msg.success, JSON.stringify(msg));
        if (msg.command === 'initialize') send('launch', { stopOnEntry: false });
        if (msg.event === 'initialized') send('setBreakpoints', { source: { path: left.uri.fsPath }, breakpoints: [{ line: 3 }] });
        if (msg.command === 'setBreakpoints') {
            assert(msg.body.breakpoints[0].verified);
            send('configurationDone');
        }
        if (msg.event === 'stopped') send('stackTrace', { threadId: 1 });
        if (msg.command === 'stackTrace') {
            stack = msg.body.stackFrames;
            send('continue', { threadId: 1 });
        }
        if (msg.event === 'output' && msg.body.category === 'stdout') output += msg.body.output;
        if (msg.event === 'exited') code = msg.body.exitCode;
        if (msg.event === 'terminated') send('disconnect');
    };
    try {
        send('initialize', { pathFormat: 'path' });
        for await (const chunk of child.stdout) {
            buffer = Buffer.concat([buffer, chunk]);
            for (;;) {
                const split = buffer.indexOf('\r\n\r\n');
                if (split < 0) break;
                const end = split + 4 + Number(buffer.toString('ascii', 0, split).split(': ')[1]);
                if (end > buffer.length) break;
                response(JSON.parse(buffer.toString('utf8', split + 4, end)));
                buffer = buffer.subarray(end);
            }
        }
        assert.equal(stderr, '');
        assert.equal(code, 0);
        assert.equal(output, '3\n');
        assert.deepEqual(stack.map(frame => frame.name), ['edge', 'first_tile', 'visible_tiles', 'main']);
        assert.equal(stack[0].source.path, left.uri.fsPath);
        assert.equal(stack[0].line, 3);
    } finally {
        child.stdin.end();
        if (child.exitCode === null) child.kill();
    }
}
async function verify() {
    const manifest = require('./package.json');
    assert.equal(require('./language.json').comments.lineComment, '//');
    assert.equal(require('./oil.tmLanguage.json').scopeName, 'source.oil');
    activate({ subscriptions: [] }, api);
    assert.deepEqual(Object.keys(commands), manifest.contributes.commands.map(c => c.command));
    const items = await completions(main);
    assert.deepEqual(errors.concat(warnings), []);
    assert(items.some(i => i.detail === 'packed_read(u64, u64) -> result needs { native, stdin }'));
    assert.equal(items.filter(i => i.label === 'print').length, 2);
    assert(items.some(i => i.label === 'order' && i.detail.includes('-> Order')));
    assert((await completions(left)).filter(i => i.label === 'edge').length === 1);
    assert(!(await completions(tile)).some(i => i.label === 'edge'));
    assert.deepEqual(diagnostics.get(main.uri.fsPath), []);
    const original = main.text;
    // The two weaker safety flags accept this write through a dynamic index.
    type(main, original + 'fn check_loan()->unit needs{native}{borrow v=packed_slice(14,1);let n=packed_set(cell(1),0);}');
    await until(() => diagnostics.get(main.uri.fsPath).length);
    assert.match(diagnostics.get(main.uri.fsPath)[0].message, /cannot prove write disjoint/);
    type(main, original + 'fn new_helper() -> u64 { 42 }');
    await until(async () => (await completions(main)).some(i => i.label === 'new_helper'));
    assert.deepEqual(diagnostics.get(main.uri.fsPath), []);
    console.log('Background --checked diagnostics and completion refresh passed');
    const draft = original.replace('    let bill', '    write("🌱"); let bill').replaceAll('\n', '\r\n');
    type(main, draft);
    const position = { line: 3, character: draft.split('\n')[3].indexOf('order') };
    const definition = await providers.provideDefinition(main, position, {});
    assert.equal(definition.uri.fsPath, stock.uri.fsPath);
    assert.deepEqual(definition.range.coords, [7, 3, 7, 8]);
    const hover = await providers.provideHover(main, position, {});
    assert.equal(hover.contents, 'fn order(stock: u64, requested: u64) -> Order');
    const refs = await providers.provideReferences(main, position, { includeDeclaration: true }, {});
    assert.equal(refs.length, 5);
    assert.equal(new Set(refs.map(r => r.uri.fsPath)).size, 3);
    console.log('Project and builtin completions, private scope, UTF-16 hover, definitions and references passed');
    const members = await completions(main, { line: 4, character: 18 });
    assert.deepEqual(members.map(i => i.label), ['filled', 'quantity']);
    const prepare = await providers.prepareRename(main, position, {});
    assert.equal(prepare.placeholder, 'order');
    assert.deepEqual(prepare.range.coords, [3, position.character, 3, position.character + 5]);
    const edits = await providers.provideRenameEdits(main, position, 'purchase', {});
    assert.equal(edits.edits.length, 5);
    assert.equal(new Set(edits.edits.map(e => e.uri.fsPath)).size, 3);
    assert(edits.edits.every(e => e.newText === 'purchase' && e.uri.fsPath.startsWith(counter + '/')));
    assert.deepEqual(edits.edits[3].range.coords, prepare.range.coords);
    await assert.rejects(providers.provideRenameEdits(main, position, 'receipt', {}), /collide/);
    await providers.prepareRename(main, position, {});
    console.log('Record completions, prepared cross-package rename, checked edits and collisions passed');
    workspace.textDocuments.push(stock);
    events.open(stock);
    await assert.rejects(providers.provideRenameEdits(main, position, 'purchase', {}), /sources changed/);
    type(stock, stock.text.replace('fn order(', 'fn supply('));
    assert.equal(await providers.provideDefinition(main, position, {}), undefined);
    const row = diagnostics.get(main.uri.fsPath)[0];
    assert(row.code && row.message && row.source === 'oil');
    assert.equal(row.range.coords[1], position.character);
    assert((await completions(main)).some(i => i.label === 'order'));
    const receipt = path.join(counter, 'src/receipt.oil');
    assert(diagnostics.get(receipt).length);
    workspace.textDocuments.pop();
    events.close(stock);
    assert(await providers.provideDefinition(main, position, {}));
    assert.deepEqual(diagnostics.get(receipt), []);
    assert.deepEqual(diagnostics.get(main.uri.fsPath), []);
    type(main, original);
    assert.equal(fs.readFileSync(main.uri.fsPath, 'utf8'), original);
    console.log('Unsaved diagnostics, unopened consumer, failed navigation and clears passed');
    const folder = workspace.workspaceFolders[1];
    assert.equal(manifest.contributes.debuggers[0].type, 'oil');
    assert.equal(manifest.contributes.breakpoints[0].language, 'oil');
    await commands['oil.debug']();
    assert.equal(started[0].folder, folder);
    assert.deepEqual(started[0].config, manifest.contributes.debuggers[0].initialConfigurations[0]);
    assert.deepEqual(providers.resolveDebugConfiguration(folder, {}), started[0].config);
    assert.throws(() => providers.resolveDebugConfiguration(folder, { request: 'attach' }), /launch only/);
    const debug = { type: 'oil', id: 'tiles', workspaceFolder: folder };
    const descriptor = await providers.createDebugAdapterDescriptor(debug);
    assert.deepEqual(descriptor.args, [tiles, '--lock-sha256',
        createHash('sha256').update(fs.readFileSync(path.join(tiles, 'Oil.lock'))).digest('hex')]);
    if (process.env.OIL_VSCODE_TEST_GDB === '1') {
        await debugTiles(descriptor);
        console.log('VS Code launcher, GDB private breakpoint, four-frame stack and native output passed');
    }
    events.debugStart(debug);
    input = pc;
    await commands['oil.address']();
    assert.equal(opened[0].target.fsPath, tile.uri.fsPath);
    const coords = opened[0].options.selection.coords;
    assert.deepEqual(coords.slice(0, 2), coords.slice(2));
    input = '0';
    await commands['oil.address']();
    assert.equal(info.length, 1);
    input = pc;
    const binary = fs.readFileSync(image);
    fs.writeFileSync(image, binary.subarray(1));
    await commands['oil.address']();
    assert.match(errors.pop(), /image_mismatch/);
    fs.writeFileSync(image, binary);
    type(left, '\n' + left.text);
    assert.deepEqual(stopped, [debug]);
    assert.match(warnings.pop(), /build input changed/);
    events.debugEnd(debug);
    await assert.rejects(providers.createDebugAdapterDescriptor(debug), /Save your Oil drafts/);
    await commands['oil.address']();
    assert.match(errors.pop(), /build_mismatch/);
    assert.equal(opened.length, 1);
    console.log('Verified PC lookup, unmapped address, modified image and draft mismatch passed');
    const lock = path.join(counter, 'Oil.lock');
    const saved = fs.readFileSync(lock);
    fs.appendFileSync(lock, '\n');
    events.watch(uri(lock));
    await until(() => warnings.length);
    assert.match(warnings.pop(), /stale_snapshot/);
    fs.writeFileSync(lock, saved);
    commands['oil.restart']();
    assert(await providers.provideDefinition(main, { line: 3, character: 23 }, {}));
    assert.deepEqual(errors.concat(warnings), []);
    console.log('Stale lock warning and restart with open documents passed');
    const bootstrap = path.join(work, 'bootstrap');
    fs.mkdirSync(path.join(bootstrap, 'agent'), { recursive: true });
    fs.mkdirSync(path.join(bootstrap, 'seeds'));
    fs.copyFileSync('bootstrap/SHA256SUMS', path.join(bootstrap, 'SHA256SUMS'));
    fs.copyFileSync('bootstrap/agent/builtins.json', path.join(bootstrap, 'agent/builtins.json'));
    fs.writeFileSync(path.join(bootstrap, 'seeds/oil-linux-' + process.arch), 'different compiler');
    workspace.getConfiguration = () => ({ get: key => key === 'checkout' ? work : null });
    commands['oil.restart']();
    assert.match(errors.pop(), /SHA256SUMS/);
    workspace.isTrusted = false;
    commands['oil.restart']();
    await assert.rejects(providers.createDebugAdapterDescriptor(debug), /trusted/);
    assert.deepEqual(await providers.provideCompletionItems(main), []);
    assert.equal(await providers.provideDefinition(main, position, {}), undefined);
    assert.deepEqual(errors.concat(warnings), []);
    console.log('Compiler mismatch and untrusted workspace refusal passed');
}

verify().finally(deactivate).catch(error => { console.error(error, warnings, errors); process.exitCode = 1; });
