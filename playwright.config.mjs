export default {
  testDir: 'e2e',
  use: { baseURL: 'http://127.0.0.1:8761/' },
  webServer: { command: 'python3 -m http.server 8761 --bind 127.0.0.1 -d docs', url: 'http://127.0.0.1:8761/', reuseExistingServer: false },
};
