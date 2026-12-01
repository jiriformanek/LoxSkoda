const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const launcher = path.join(__dirname, '../packaging/dsm/ui/launcher.js');
const {bridgeHostname} = require(launcher);

test('Direct QuickConnect hostname resolves to the embedded LAN address', () => {
    assert.equal(bridgeHostname('192-168-2-90.storageformanek.direct.quickconnect.to'), '192.168.2.90');
});

test('ordinary DNS names, LAN addresses and IPv6 are retained', () => {
    for (const host of ['nas.example', '192.168.2.90', '[::1]', 'storageformanek.quickconnect.to']) {
        assert.equal(bridgeHostname(host), host);
    }
});

test('invalid addresses and other domains are never converted', () => {
    for (const host of ['999-168-2-90.nas.direct.quickconnect.to', '192-168-2-90.example.com']) {
        assert.equal(bridgeHostname(host), host);
    }
});

test('launcher navigates to the LAN settings port after loading connection metadata', async () => {
    const elements = {host: {}, port: {value: '8080'}, 'connection-note': {}, open: {
        addEventListener: (name, handler) => {elements.submit = handler;}
    }};
    let destination;
    const context = {
        document: {getElementById: name => elements[name]},
        location: {hostname: '192-168-2-90.storageformanek.direct.quickconnect.to', assign: url => {destination = url;}},
        URL,
        fetch: async () => ({json: async () => ({port: 8082})})
    };
    vm.runInNewContext(fs.readFileSync(launcher, 'utf8'), context);
    await new Promise(setImmediate);
    elements.submit({preventDefault() {}});
    assert.equal(destination, 'http://192.168.2.90:8082/settings');
    elements.host.value = 'nas.example/unexpected-path';
    destination = undefined;
    elements.submit({preventDefault() {}});
    assert.equal(destination, undefined);
    assert.match(elements['connection-note'].textContent, /only a NAS IP address or hostname/);
});
