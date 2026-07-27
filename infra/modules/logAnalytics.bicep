// Log Analytics workspace + custom tables + Data Collection Endpoint (DCE)
// and Data Collection Rule (DCR) for the collectors' Logs Ingestion API
// writes, plus workspace-based Application Insights.
//
// One DCR stream per custom table; column schemas mirror the row shapes
// produced by collectors/collectors_impl/*.py `transform()` functions —
// keep both in sync. Each table's column list is defined once as a `var`
// and reused for both the table's own schema and the DCR's stream
// declaration, rather than reading it back off the table resource — a
// resource property reference there isn't resolvable early enough for
// Bicep's dependency analysis (BCP178).
@description('Location for all resources in this module.')
param location string

@description('Log Analytics workspace resource name.')
param workspaceName string

@description('Data Collection Endpoint resource name.')
param dceName string

@description('Data Collection Rule resource name.')
param dcrName string

@description('Log Analytics retention in days.')
@minValue(30)
@maxValue(730)
param retentionInDays int = 90

@description('Tags applied to all resources in this module.')
param tags object = {}

var complianceColumns = [
  { name: 'TimeGenerated', type: 'datetime' }
  { name: 'DeviceId', type: 'string' }
  { name: 'DeviceName', type: 'string' }
  { name: 'OwnerUPN', type: 'string' }
  { name: 'ComplianceState', type: 'string' }
  { name: 'OperatingSystem', type: 'string' }
  { name: 'OSVersion', type: 'string' }
  { name: 'Manufacturer', type: 'string' }
  { name: 'Model', type: 'string' }
  { name: 'LastSyncDateTime', type: 'string' }
  { name: 'IsEncrypted', type: 'boolean' }
  { name: 'ManagementAgent', type: 'string' }
  { name: 'IsAzureADRegistered', type: 'boolean' }
  { name: 'IsJailBroken', type: 'string' }
]

var alertsColumns = [
  { name: 'TimeGenerated', type: 'datetime' }
  { name: 'AlertId', type: 'string' }
  { name: 'Title', type: 'string' }
  { name: 'Severity', type: 'string' }
  { name: 'Category', type: 'string' }
  { name: 'Status', type: 'string' }
  { name: 'Classification', type: 'string' }
  { name: 'Determination', type: 'string' }
  { name: 'CreatedDateTime', type: 'string' }
  { name: 'LastUpdateDateTime', type: 'string' }
  { name: 'ThreatFamilyName', type: 'string' }
  { name: 'DetectionSource', type: 'string' }
  { name: 'MitreTechniques', type: 'string' }
  { name: 'DeviceName', type: 'string' }
  { name: 'UserPrincipalName', type: 'string' }
  { name: 'AsrRuleName', type: 'string' }
]

var secureScoreColumns = [
  { name: 'TimeGenerated', type: 'datetime' }
  { name: 'RecordType', type: 'string' }
  { name: 'CurrentScore', type: 'real' }
  { name: 'MaxScore', type: 'real' }
  { name: 'PercentageScore', type: 'real' }
  { name: 'ControlName', type: 'string' }
  { name: 'ControlCategory', type: 'string' }
  { name: 'ControlScore', type: 'real' }
  { name: 'ControlMaxScore', type: 'real' }
  { name: 'ImplementationStatus', type: 'string' }
]

var staleDevicesColumns = [
  { name: 'TimeGenerated', type: 'datetime' }
  { name: 'DeviceId', type: 'string' }
  { name: 'DeviceName', type: 'string' }
  { name: 'OwnerUPN', type: 'string' }
  { name: 'LastSyncDateTime', type: 'string' }
  { name: 'DaysSinceSync', type: 'int' }
  { name: 'OperatingSystem', type: 'string' }
  { name: 'ComplianceState', type: 'string' }
]

var signInFailuresColumns = [
  { name: 'TimeGenerated', type: 'datetime' }
  { name: 'SignInId', type: 'string' }
  { name: 'UserPrincipalName', type: 'string' }
  { name: 'AppDisplayName', type: 'string' }
  { name: 'ErrorCode', type: 'int' }
  { name: 'FailureReason', type: 'string' }
  { name: 'ConditionalAccessStatus', type: 'string' }
  { name: 'CAPolicyNames', type: 'string' }
  { name: 'IPAddress', type: 'string' }
  { name: 'Location', type: 'string' }
  { name: 'DeviceOS', type: 'string' }
  { name: 'ClientAppUsed', type: 'string' }
  { name: 'CreatedDateTime', type: 'string' }
]

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: workspaceName
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: retentionInDays
    publicNetworkAccessForIngestion: 'Enabled'
    publicNetworkAccessForQuery: 'Enabled'
  }
}

// ---- Custom tables -------------------------------------------------------
// TimeGenerated is implicit on every workspace table and must not be
// redeclared, but it's still listed in the column vars above since the DCR
// stream declaration must include it explicitly.

resource tableCompliance 'Microsoft.OperationalInsights/workspaces/tables@2022-10-01' = {
  parent: workspace
  name: 'SecDeviceCompliance_CL'
  properties: {
    schema: {
      name: 'SecDeviceCompliance_CL'
      columns: complianceColumns
    }
    retentionInDays: retentionInDays
    plan: 'Analytics'
  }
}

resource tableAlerts 'Microsoft.OperationalInsights/workspaces/tables@2022-10-01' = {
  parent: workspace
  name: 'SecDefenderAlerts_CL'
  properties: {
    schema: {
      name: 'SecDefenderAlerts_CL'
      columns: alertsColumns
    }
    retentionInDays: retentionInDays
    plan: 'Analytics'
  }
}

resource tableSecureScore 'Microsoft.OperationalInsights/workspaces/tables@2022-10-01' = {
  parent: workspace
  name: 'SecSecureScore_CL'
  properties: {
    schema: {
      name: 'SecSecureScore_CL'
      columns: secureScoreColumns
    }
    retentionInDays: retentionInDays
    plan: 'Analytics'
  }
}

resource tableStaleDevices 'Microsoft.OperationalInsights/workspaces/tables@2022-10-01' = {
  parent: workspace
  name: 'SecStaleDevices_CL'
  properties: {
    schema: {
      name: 'SecStaleDevices_CL'
      columns: staleDevicesColumns
    }
    retentionInDays: retentionInDays
    plan: 'Analytics'
  }
}

resource tableSignInFailures 'Microsoft.OperationalInsights/workspaces/tables@2022-10-01' = {
  parent: workspace
  name: 'SecSignInFailures_CL'
  properties: {
    schema: {
      name: 'SecSignInFailures_CL'
      columns: signInFailuresColumns
    }
    retentionInDays: retentionInDays
    plan: 'Analytics'
  }
}

// ---- Data Collection Endpoint + Rule --------------------------------------

resource dce 'Microsoft.Insights/dataCollectionEndpoints@2023-03-11' = {
  name: dceName
  location: location
  tags: tags
  properties: {
    networkAcls: {
      publicNetworkAccess: 'Enabled'
    }
  }
}

resource dcr 'Microsoft.Insights/dataCollectionRules@2023-03-11' = {
  name: dcrName
  location: location
  tags: tags
  // Explicit dependsOn: the tables must exist before the DCR routes data to
  // them. There's no implicit dependency here since the stream declarations
  // below use the shared column `var`s rather than reading the table
  // resources' properties back (see the file header comment).
  dependsOn: [
    tableCompliance
    tableAlerts
    tableSecureScore
    tableStaleDevices
    tableSignInFailures
  ]
  properties: {
    dataCollectionEndpointId: dce.id
    streamDeclarations: {
      'Custom-SecDeviceCompliance_CL': {
        columns: complianceColumns
      }
      'Custom-SecDefenderAlerts_CL': {
        columns: alertsColumns
      }
      'Custom-SecSecureScore_CL': {
        columns: secureScoreColumns
      }
      'Custom-SecStaleDevices_CL': {
        columns: staleDevicesColumns
      }
      'Custom-SecSignInFailures_CL': {
        columns: signInFailuresColumns
      }
    }
    destinations: {
      logAnalytics: [
        {
          workspaceResourceId: workspace.id
          name: 'destination-law'
        }
      ]
    }
    dataFlows: [
      { streams: ['Custom-SecDeviceCompliance_CL'], destinations: ['destination-law'], outputStream: 'Custom-SecDeviceCompliance_CL' }
      { streams: ['Custom-SecDefenderAlerts_CL'], destinations: ['destination-law'], outputStream: 'Custom-SecDefenderAlerts_CL' }
      { streams: ['Custom-SecSecureScore_CL'], destinations: ['destination-law'], outputStream: 'Custom-SecSecureScore_CL' }
      { streams: ['Custom-SecStaleDevices_CL'], destinations: ['destination-law'], outputStream: 'Custom-SecStaleDevices_CL' }
      { streams: ['Custom-SecSignInFailures_CL'], destinations: ['destination-law'], outputStream: 'Custom-SecSignInFailures_CL' }
    ]
  }
}

output workspaceResourceId string = workspace.id
output workspaceCustomerId string = workspace.properties.customerId
output workspaceName string = workspace.name
output dceEndpoint string = dce.properties.logsIngestion.endpoint
output dcrImmutableId string = dcr.properties.immutableId
output dcrId string = dcr.id
output dcrName string = dcr.name
