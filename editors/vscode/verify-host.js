'use strict';

// Optional extension-host test. verify.sh creates an isolated VS Code
// profile, a fresh extensions directory and a disposable locked counter.
const assert = require('node:assert/strict');
const { setTimeout: delay } = require('node:timers/promises');
const vscode = require('vscode');

async function waitUntil(predicate, description) {
    for (let i = 0; i < 200; i++) {
        if (predicate()) return;
        await delay(50);
    }
    throw new Error('Timed out waiting for ' + description);
}

async function run() {
    const { workspace, commands, debug } = vscode;
    const folder = workspace.workspaceFolders[0];
    assert.equal(folder.uri.fsPath, process.env.OIL_EDITOR_TEST_PROJECT, 'Use the disposable verify.sh project');
    const main = vscode.Uri.joinPath(folder.uri, 'src/main.oil');
    const stock = vscode.Uri.joinPath(folder.uri, 'vendor/stock/order.oil');
    const doc = await workspace.openTextDocument(main);
    await vscode.window.showTextDocument(doc);
    assert(workspace.isTrusted, 'Use a trusted test workspace');
    assert.equal(doc.languageId, 'oil');
    await vscode.extensions.getExtension('nearbycoder.oil').activate();
    const at = new vscode.Position(3, 23);
    const definitions = await commands.executeCommand('vscode.executeDefinitionProvider', main, at);
    assert.equal(definitions[0].uri.fsPath, stock.fsPath);
    const items = await commands.executeCommand('vscode.executeCompletionItemProvider', main, new vscode.Position(4, 18));
    assert(items.items.some(i => i.label === 'quantity' && i.detail === 'quantity: u64'));
    const rename = await commands.executeCommand('vscode.executeDocumentRenameProvider', main, at, 'purchase');
    assert.equal(rename.size, 3);
    assert.equal(rename.entries().flatMap(([, edits]) => edits).length, 5);

    let active, stopped, ended, output = '';
    const tracker = debug.registerDebugAdapterTrackerFactory('oil', {
        createDebugAdapterTracker(session) {
            active = session;
            return {
                onDidSendMessage(message) {
                    if (message.event === 'stopped') stopped = message.body;
                    if (message.event === 'terminated') ended = true;
                    if (message.event === 'output' && message.body.category === 'stdout') output += message.body.output;
                }
            };
        }
    });
    const bp = new vscode.SourceBreakpoint(new vscode.Location(stock, new vscode.Position(8, 0)));
    debug.addBreakpoints([bp]);
    try {
        const config = { type: 'oil', name: 'Verify Oil', request: 'launch', stopOnEntry: false };
        assert(await debug.startDebugging(folder, config));
        await waitUntil(() => stopped, 'a source breakpoint');
        assert.equal(stopped.reason, 'breakpoint');
        const stack = await active.customRequest('stackTrace', { threadId: stopped.threadId });
        assert.deepEqual(stack.stackFrames.map(f => f.name), ['order', 'main']);
        assert.equal(stack.stackFrames[0].source.path, stock.fsPath);
        assert.equal(stack.stackFrames[0].line, 9);
        await active.customRequest('continue', { threadId: stopped.threadId });
        await waitUntil(() => ended, 'the child to exit');
        assert.equal(output, 'Remaining stock: 12\n');
    } finally {
        debug.removeBreakpoints([bp]);
        if (active && !ended) await debug.stopDebugging(active);
        tracker.dispose();
    }
    // Exercise VS Code's own edit application. The shell verifier checks
    // the edited files against the original project test baseline.
    assert(await workspace.applyEdit(rename));
    assert(doc.getText().includes('receipt(purchase(20, 8))'));
    for (const [uri] of rename.entries()) {
        const draft = await workspace.openTextDocument(uri);
        assert(draft.getText().includes('purchase('), 'Missing draft in ' + uri.fsPath);
        if (draft.isDirty) assert(await draft.save());
    }
    for (const [uri] of rename.entries()) {
        const text = Buffer.from(await workspace.fs.readFile(uri)).toString();
        assert(text.includes('purchase('), 'Missing rename in ' + uri.fsPath + '\n' + text);
    }
    console.log('Oil extension host passed on VS Code ' + vscode.version);
}

module.exports = { run };
