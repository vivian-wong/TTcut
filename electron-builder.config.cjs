const version = require('./package.json').version;
const updateChannel = version.includes('-') ? 'beta' : 'latest';
const owner = process.env.TTCUT_GITHUB_OWNER || 'vivian-wong';
const repo = process.env.TTCUT_GITHUB_REPO || 'TTcut';

module.exports = {
  appId: 'com.weiye.ttcut',
  productName: 'TTcut',
  asar: true,
  directories: {
    output: 'out/make',
    buildResources: 'public',
  },
  artifactName: 'TTcut-${version}-${arch}.${ext}',
  generateUpdatesFilesForAllChannels: true,
  publish: [{
    provider: 'github',
    owner,
    repo,
    channel: updateChannel,
  }],
  mac: {
    target: [
      { target: 'dmg', arch: ['arm64', 'x64'] },
      { target: 'zip', arch: ['arm64', 'x64'] },
    ],
    icon: process.env.TTCUT_MAC_ICON || 'public/ttcut-icon.png',
    category: 'public.app-category.sports',
    hardenedRuntime: Boolean(process.env.TTCUT_MAC_SIGNING_IDENTITY),
    gatekeeperAssess: false,
  },
  dmg: {
    title: 'TTcut',
    icon: process.env.TTCUT_MAC_ICON || 'public/ttcut-icon.png',
    sign: Boolean(process.env.TTCUT_MAC_SIGNING_IDENTITY),
  },
};
