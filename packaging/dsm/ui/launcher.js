function bridgeHostname(hostname) {
    // Synology Direct QuickConnect names can embed the NAS's local IPv4 address.
    const direct = /^(\d{1,3})-(\d{1,3})-(\d{1,3})-(\d{1,3})\.[a-z0-9.-]+\.direct\.quickconnect\.to$/i.exec(hostname);
    if (direct && direct.slice(1).every(part => Number(part) <= 255)) {
        return direct.slice(1).join('.');
    }
    return hostname;
}

if (typeof document !== 'undefined') {
    document.getElementById('host').value = bridgeHostname(location.hostname);
    fetch('connection.json', {cache: 'no-store'}).then(response => response.json()).then(data => {
        if (Number.isInteger(data.port)) document.getElementById('port').value = data.port;
    }).catch(() => {});
    document.getElementById('open').addEventListener('submit', event => {
        event.preventDefault();
        try {
            const host = document.getElementById('host').value.trim();
            const url = new URL('http://' + host);
            if (url.pathname !== '/' || url.port || url.username || url.password || url.search || url.hash) {
                throw Error('Enter only a NAS IP address or hostname, without a port or path.');
            }
            url.port = document.getElementById('port').value;
            url.pathname = '/settings';
            location.assign(url.href);
        } catch (error) {
            document.getElementById('connection-note').textContent = error.message;
        }
    });
}

if (typeof module !== 'undefined') module.exports = {bridgeHostname};
