// Security Reporting Dashboard (EP-4) — root deployment.
// Scope: resource-group level. Deploy with:
//   az deployment group create -g <rg> -f infra/main.bicep -p infra/main.parameters.dev.json
targetScope = 'resourceGroup'

@description('Azure region for all resources.')
param location string = resourceGroup().location

@description('Short name prefix for all resources, e.g. secdash-dev.')
@minLength(3)
@maxLength(16)
param namePrefix string

@description('Log Analytics retention in days.')
param logRetentionInDays int = 90

@description('Entra tenant ID (shared by the Graph app registration and Easy Auth).')
param aadTenantId string

@description('Entra app registration (client) ID used for Graph app-only auth by the collectors.')
param graphClientId string

@description('Entra app registration (client) ID used for App Service Easy Auth on the dashboard web app.')
param webAadClientId string

@description('App Service plan SKU for the dashboard web app.')
param appServicePlanSku string = 'B1'

@description('Provision the web app "preview" deployment slot for dev-branch validation.')
param deployPreviewSlot bool = false

@description('Tags applied to every resource in this deployment.')
param tags object = {
  project: 'EP-4-security-dashboard'
  managedBy: 'bicep'
}

// Built-in role definition IDs (immutable across tenants).
var monitoringMetricsPublisherRoleId = '3913510d-42f4-4e42-8a64-420c390055eb'
var logAnalyticsReaderRoleId = '73c42c96-874c-492b-b04d-ab87d138a893'

// ---- Single source of truth for every resource name --------------------
// Every child module receives its resource name(s) as an explicit param
// rather than re-deriving them from `namePrefix` internally. Two independent
// copies of the same naming formula (one here, one per module) is exactly
// the kind of thing that silently drifts — rename a suffix in one place and
// the RBAC `existing` lookups below would target a resource that no longer
// exists. Computing names once, here, and threading them down removes that
// failure mode entirely.
var workspaceName = '${namePrefix}-law'
var dceName = '${namePrefix}-dce'
var dcrName = '${namePrefix}-dcr'
var appInsightsName = '${namePrefix}-appi'
var functionAppName = '${namePrefix}-func'
var functionAppPlanName = '${namePrefix}-func-plan'
var functionStorageAccountName = take(toLower(replace('${namePrefix}fnsa', '-', '')), 24)
var webAppName = '${namePrefix}-web'
var webAppPlanName = '${namePrefix}-web-plan'

module logAnalytics 'modules/logAnalytics.bicep' = {
  name: 'logAnalytics'
  params: {
    location: location
    workspaceName: workspaceName
    dceName: dceName
    dcrName: dcrName
    retentionInDays: logRetentionInDays
    tags: tags
  }
}

module appInsights 'modules/appInsights.bicep' = {
  name: 'appInsights'
  params: {
    location: location
    appInsightsName: appInsightsName
    logAnalyticsWorkspaceId: logAnalytics.outputs.workspaceId
    tags: tags
  }
}

module functionApp 'modules/functionApp.bicep' = {
  name: 'functionApp'
  params: {
    location: location
    functionAppName: functionAppName
    planName: functionAppPlanName
    storageAccountName: functionStorageAccountName
    dceEndpoint: logAnalytics.outputs.dceEndpoint
    dcrImmutableId: logAnalytics.outputs.dcrImmutableId
    appInsightsConnectionString: appInsights.outputs.connectionString
    graphTenantId: aadTenantId
    graphClientId: graphClientId
    tags: tags
  }
}

module appService 'modules/appService.bicep' = {
  name: 'appService'
  params: {
    location: location
    webAppName: webAppName
    planName: webAppPlanName
    appServicePlanSku: appServicePlanSku
    logAnalyticsWorkspaceId: logAnalytics.outputs.workspaceId
    appInsightsConnectionString: appInsights.outputs.connectionString
    aadTenantId: aadTenantId
    aadClientId: webAadClientId
    deployPreviewSlot: deployPreviewSlot
    tags: tags
  }
}

// ---- RBAC: least-privilege, scoped to the specific DCR / workspace -------
//
// The `existing` lookups below use the `workspaceName`/`dcrName` vars
// defined above (not the modules' outputs), because a role assignment's
// `name`/`scope` must be resolvable at the start of deployment —
// referencing a module *output* there trips Bicep's BCP120 check even when
// the underlying value is in fact deterministic. `dependsOn: [logAnalytics]`
// restores the correct deployment ordering that the output-based reference
// would otherwise have given us implicitly.

resource dcrExisting 'Microsoft.Insights/dataCollectionRules@2023-03-11' existing = {
  name: dcrName
  dependsOn: [
    logAnalytics
  ]
}

resource workspaceExisting 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: workspaceName
  dependsOn: [
    logAnalytics
  ]
}

// Collector Function App -> write access to its DCR only (Logs Ingestion API).
// The GUID seed uses `functionAppName` (deterministic) rather than the
// module's principalId output — only `properties.principalId` needs the
// real runtime value.
resource functionDcrRoleAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(dcrExisting.id, functionAppName, monitoringMetricsPublisherRoleId)
  scope: dcrExisting
  properties: {
    principalId: functionApp.outputs.functionAppPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', monitoringMetricsPublisherRoleId)
  }
}

// Dashboard web app -> read access to the workspace only (KQL queries).
resource webAppWorkspaceRoleAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(workspaceExisting.id, webAppName, logAnalyticsReaderRoleId)
  scope: workspaceExisting
  properties: {
    principalId: appService.outputs.webAppPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', logAnalyticsReaderRoleId)
  }
}

output workspaceName string = logAnalytics.outputs.workspaceName
output functionAppName string = functionApp.outputs.functionAppName
output webAppName string = appService.outputs.webAppName
output webAppDefaultHostName string = appService.outputs.defaultHostName
