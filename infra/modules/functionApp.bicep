// Python 3.11 Azure Functions app (Consumption plan) hosting the timer
// collectors, plus its storage account (AzureWebJobsStorage + the
// watermark-blob container). The role assignment granting this app's
// managed identity write access to the DCR (Logs Ingestion API) lives in
// main.bicep, scoped to the specific DCR — see the comment there for why.
@description('Location for all resources in this module.')
param location string

@description('Function App resource name.')
param functionAppName string

@description('App Service plan resource name for the Function App.')
param planName string

@description('Storage account resource name (must already satisfy Azure storage naming rules: lowercase alphanumeric, 3-24 chars).')
@minLength(3)
@maxLength(24)
param storageAccountName string

@description('Data Collection Endpoint (logs ingestion) URL.')
param dceEndpoint string

@description('Data Collection Rule immutable ID.')
param dcrImmutableId string

@description('Application Insights connection string.')
@secure()
param appInsightsConnectionString string

@description('Entra tenant ID the Graph app registration lives in.')
param graphTenantId string

@description('Entra app registration (client) ID used for Graph app-only auth.')
param graphClientId string

@description('Tags applied to all resources in this module.')
param tags object = {}

resource storage 'Microsoft.Storage/storageAccounts@2023-01-01' = {
  name: storageAccountName
  location: location
  tags: tags
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-01-01' = {
  parent: storage
  name: 'default'
}

resource watermarkContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-01-01' = {
  parent: blobService
  name: 'collector-watermarks'
  properties: {
    publicAccess: 'None'
  }
}

resource plan 'Microsoft.Web/serverfarms@2023-01-01' = {
  name: planName
  location: location
  tags: tags
  sku: {
    name: 'Y1'
    tier: 'Dynamic'
  }
  properties: {
    reserved: true // Linux
  }
}

resource functionApp 'Microsoft.Web/sites@2023-01-01' = {
  name: functionAppName
  location: location
  tags: tags
  kind: 'functionapp,linux'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'Python|3.11'
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      appSettings: [
        { name: 'AzureWebJobsStorage', value: 'DefaultEndpointsProtocol=https;AccountName=${storage.name};AccountKey=${storage.listKeys().keys[0].value};EndpointSuffix=${environment().suffixes.storage}' }
        { name: 'FUNCTIONS_EXTENSION_VERSION', value: '~4' }
        { name: 'FUNCTIONS_WORKER_RUNTIME', value: 'python' }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsightsConnectionString }
        { name: 'WATERMARK_CONTAINER', value: 'collector-watermarks' }
        { name: 'LOGS_DCE_ENDPOINT', value: dceEndpoint }
        { name: 'LOGS_DCR_IMMUTABLE_ID', value: dcrImmutableId }
        { name: 'GRAPH_TENANT_ID', value: graphTenantId }
        { name: 'GRAPH_CLIENT_ID', value: graphClientId }
        // GRAPH_CLIENT_SECRET is deliberately NOT set here — provision it
        // out-of-band via `az functionapp config appsettings set` from a
        // Key Vault reference, or switch to a certificate credential. Never
        // commit a client secret to a parameters file.
        { name: 'STALE_DEVICE_THRESHOLD_DAYS', value: '30' }
        { name: 'SIGNIN_LOOKBACK_HOURS', value: '26' }
      ]
    }
  }
}

output functionAppName string = functionApp.name
output functionAppPrincipalId string = functionApp.identity.principalId
output storageAccountName string = storage.name
