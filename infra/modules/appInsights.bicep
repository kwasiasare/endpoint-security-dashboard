// Workspace-based Application Insights, shared by the Function App and the
// FastAPI web app for request/exception telemetry.
@description('Location for the Application Insights resource.')
param location string

@description('Name prefix used to derive the resource name.')
param namePrefix string

@description('Resource ID of the Log Analytics workspace to back this Application Insights instance.')
param logAnalyticsWorkspaceId string

@description('Tags applied to the resource.')
param tags object = {}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${namePrefix}-appi'
  location: location
  tags: tags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logAnalyticsWorkspaceId
    IngestionMode: 'LogAnalytics'
    publicNetworkAccessForIngestion: 'Enabled'
    publicNetworkAccessForQuery: 'Enabled'
  }
}

output connectionString string = appInsights.properties.ConnectionString
output instrumentationKey string = appInsights.properties.InstrumentationKey
output appInsightsId string = appInsights.id
