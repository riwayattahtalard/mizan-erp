// Metro en monorepo npm workspaces : l'app vit dans apps/agent mais ses
// dépendances (et le package @mizan/core) sont remontées à la racine mobile/.
// Sans watchFolders, une modification de packages/core ne déclencherait aucun
// rebuild ; sans nodeModulesPaths, Metro ne résoudrait pas les dépendances
// hoistées.
const { getDefaultConfig } = require('expo/metro-config');
const path = require('path');

const projectRoot = __dirname;
const workspaceRoot = path.resolve(projectRoot, '../..');

const config = getDefaultConfig(projectRoot);

config.watchFolders = [workspaceRoot];
config.resolver.nodeModulesPaths = [
  path.resolve(projectRoot, 'node_modules'),
  path.resolve(workspaceRoot, 'node_modules'),
];
// Empêche Metro de remonter au-delà du workspace et d'y trouver un doublon de
// react/react-native (deux copies de React = écran blanc au démarrage).
config.resolver.disableHierarchicalLookup = true;

module.exports = config;
