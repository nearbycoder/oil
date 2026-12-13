'use strict';

const { spawn } = require('node:child_process');

// oprojls sends only Content-Length, in bytes. A chunk may contain a partial
// UTF-8 scalar, half a header, or several diagnostics and a response.
class Client {
    constructor(launcher, args, notify, failed) {
        const child = this.child = spawn(launcher, args);
        this.pending = new Map();
        this.next = 0;
        let stderr = '';
        const fail = error => {
            if (this.error) return;
            this.error = error;
            for (const { reject } of this.pending.values()) reject(error);
            this.pending.clear();
            if (!this.stopping) failed(error);
        };
        child.on('error', fail);
        child.stdin.on('error', fail);
        child.stderr.on('data', data => { stderr = (stderr + data).slice(-2048); });
        child.on('close', code => fail(new Error(stderr.trim() || `oprojls exited (${code})`)));
        let buffer = Buffer.alloc(0);
        child.stdout.on('data', chunk => {
            buffer = Buffer.concat([buffer, chunk]);
            try {
                while (true) {
                    const split = buffer.indexOf('\r\n\r\n');
                    if (split < 0 && buffer.length < 8192) return;
                    const header = /^Content-Length: (\d+)$/i.exec(buffer.toString('ascii', 0, split));
                    if (!header) throw new Error('Invalid oprojls header');
                    const end = split + 4 + Number(header[1]);
                    if (buffer.length < end) return;
                    const msg = JSON.parse(buffer.toString('utf8', split + 4, end));
                    buffer = buffer.subarray(end);
                    if (msg.method) notify(msg.method, msg.params);
                    else {
                        const request = this.pending.get(msg.id);
                        this.pending.delete(msg.id);
                        if (msg.error) request.reject(new Error(msg.error.message));
                        else request.resolve(msg.result);
                    }
                }
            } catch (error) {
                child.kill();
                fail(error);
            }
        });
    }

    send(method, params, id) {
        if (this.error) return;
        const data = JSON.stringify({ jsonrpc: '2.0', id, method, params });
        this.child.stdin.write(`Content-Length: ${Buffer.byteLength(data)}\r\n\r\n${data}`);
    }

    request(method, params = {}) {
        if (this.error) return Promise.reject(this.error);
        return new Promise((resolve, reject) => {
            this.pending.set(++this.next, { resolve, reject });
            this.send(method, params, this.next);
        });
    }

    async stop() {
        this.stopping = true;
        const timer = setTimeout(() => this.child.kill(), 2000);
        try {
            await this.request('shutdown', null);
            this.send('exit', null);
            this.child.stdin.end();
        } catch {
            this.child.kill();
        } finally {
            clearTimeout(timer);
        }
    }
}

module.exports = { Client };
