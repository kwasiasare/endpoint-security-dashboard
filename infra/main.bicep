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

module logAnalytics 'modules/logAnalytics.bicep' = {
  name: 'logAnalytics'
  params: {
    location: location
    namePrefix: namePrefix
    retentionInDays: logRetentionInDays
    tags: tags
  }
}

module appInsights 'modules/appInsights.bicep' = {
  name: 'appInsights'
  params: {
    location: location
    namePrefix: namePrefix
    logAnalyticsWorkspaceId: logAnalytics.outputs.workspaceId
    tags: tags
  }
}

module functionApp 'modules/functionApp.bicep' = {
  name: 'functionApp'
  params: {
    location: location
    namePrefix: namePrefix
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
    namePrefix: namePrefix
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
// The `existing` lookups below use names computed locally from `namePrefix`
// (matching the internal naming in modules/logAnalytics.bicep) rather than
// the module's outputs, because a role assignment's `name`/`scope` must be
// resolvable at the start of deployment — referencing a module *output*
// there trips Bicep's BCP120 check even when the underlying value is in
// fact deterministic. `dependsOn: [logAnalytics]` restores the correct
// deployment ordering that the output-based reference would otherwise have
// given us implicitly.
var dcrNameComputed = '${namePrefix}-dcr'
var workspaceNameComputed = '${namePrefix}-law'

resource dcrExisting 'Microsoft.Insights/dataCollectionRules@2023-03-11' existing = {
  name: dcrNameComputed
  dependsOn: [
    logAnalytics
  ]
}

resource workspaceExisting 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: workspaceNameComputed
  dependsOn: [
    logAnalytics
  ]
}

// The GUID seed for each role assignment `name` must be resolvable at the
// start of deployment, so it's built from the (deterministic, param-derived)
// resource names rather than the modules' principalId outputs — only the
// `properties.principalId` value itself needs the real runtime output.
var functionAppNameComputed = '${namePrefix}-func'
var webAppNameComputed = '${namePrefix}-web'

// Collector Function App -> write access to its DCR only (Logs Ingestion API).
resource functionDcrRoleAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(dcrExisting.id, functionAppNameComputed, monitoringMetricsPublisherRoleId)
  scope: dcrExisting
  properties: {
    principalId: functionApp.outputs.functionAppPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', monitoringMetricsPublisherRoleId)
  }
}

// Dashboard web app -> read access to the workspace only (KQL queries).
resource webAppWorkspaceRoleAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(workspaceExisting.id, webAppNameComputed, logAnalyticsReaderRoleId)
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
