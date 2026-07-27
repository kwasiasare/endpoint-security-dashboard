// EP-5: Azure Container Registry (Basic, admin disabled) + Container Apps
// Environment + Container App hosting the containerized dashboard
// (app/Dockerfile, pushed by .github/workflows/image.yml). Becomes the
// canonical home of the P4 dashboard once validated — see the README
// "Containers" section for the ACA-vs-AKS decision and the plan for
// retiring the App Service (modules/appService.bicep) afterwards.
//
// The Container Apps Environment's Log Analytics wiring uses
// `listKeys()` on the existing workspace, the same pattern
// modules/functionApp.bicep already uses for its storage account
// connection string — a shared-key read at deploy time, never persisted
// to a parameter file.
@description('Location for all resources in this module.')
param location string

@description('Azure Container Registry resource name (alphanumeric only, 5-50 chars).')
@minLength(5)
@maxLength(50)
param acrName string

@description('Container Apps managed environment resource name.')
param containerAppEnvName string

@description('Container App resource name (the dashboard).')
param containerAppName string

@description('Name of the existing Log Analytics workspace (modules/logAnalytics.bicep) backing this Container Apps environment.')
param logAnalyticsWorkspaceName string

@description('Customer ID (workspace GUID) of the Log Analytics workspace the app queries at runtime via LogsQueryClient.query_workspace (KQL via azure-monitor-query) — NOT the ARM resource ID.')
param logAnalyticsWorkspaceCustomerId string

@description('Entra tenant ID for the Container App auth (Entra ID) provider.')
param aadTenantId string

@description('Entra app registration (client) ID used for the Container App Entra ID auth provider — mirrors the App Service Easy Auth aadClientId param.')
param aadClientId string

@description('Full container image reference, e.g. <acrName>.azurecr.io/secdash-web:<tag>. Defaults to Microsoft\'s public ACA quickstart image so the environment/app can be deployed before the first image.yml push — swap to the real tag once one exists.')
param containerImage string = 'mcr.microsoft.com/k8se/quickstart:latest'

@description('Tags applied to all resources in this module.')
param tags object = {}

resource lawExisting 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: logAnalyticsWorkspaceName
}

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: acrName
  location: location
  tags: tags
  sku: {
    name: 'Basic'
  }
  properties: {
    adminUserEnabled: false // identity-based pulls only (AcrPull role, assigned in main.bicep)
    publicNetworkAccess: 'Enabled'
  }
}

resource containerAppEnv 'Microsoft.App/managedEnvironments@2023-05-01' = {
  name: containerAppEnvName
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: lawExisting.properties.customerId
        sharedKey: lawExisting.listKeys().primarySharedKey
      }
    }
    // Consumption-only environment (no dedicated workload profiles) — the
    // cheapest ACA option, matching the plan's "Container Apps (consumption)"
    // scope.
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
  }
}

resource containerApp 'Microsoft.App/containerApps@2023-05-01' = {
  name: containerAppName
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    managedEnvironmentId: containerAppEnv.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        transport: 'auto'
        allowInsecure: false
      }
      registries: [
        {
          server: acr.properties.loginServer
          identity: 'system' // AcrPull role assigned to this app's managed identity in main.bicep
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'secdash-web'
          image: containerImage
          resources: {
            // Smallest ACA consumption allocation that comfortably runs a
            // single-worker uvicorn/FastAPI process.
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          env: [
            { name: 'DEMO_DATA', value: '0' }
            { name: 'LOG_ANALYTICS_WORKSPACE_ID', value: logAnalyticsWorkspaceCustomerId }
          ]
          probes: [
            {
              type: 'Liveness'
              httpGet: {
                path: '/healthz'
                port: 8000
              }
              initialDelaySeconds: 10
              periodSeconds: 30
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/healthz'
                port: 8000
              }
              initialDelaySeconds: 5
              periodSeconds: 10
            }
          ]
        }
      ]
      scale: {
        minReplicas: 0 // scale-to-zero when idle — consumption plan, cost control
        maxReplicas: 3
      }
    }
  }
}

// Entra ID auth for the Container App — same shape as the App Service Easy
// Auth in modules/appService.bicep (redirect unauthenticated browsers to
// login). ACA has no "Easy Auth" umbrella; this authConfigs child resource
// is the platform's equivalent.
resource containerAppAuth 'Microsoft.App/containerApps/authConfigs@2023-05-01' = {
  parent: containerApp
  name: 'current'
  properties: {
    globalValidation: {
      unauthenticatedClientAction: 'RedirectToLoginPage'
      redirectToProvider: 'azureactivedirectory'
    }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: aadClientId
          openIdIssuer: 'https://sts.windows.net/${aadTenantId}/'
        }
        validation: {
          defaultAuthorizationPolicy: {
            allowedApplications: [
              aadClientId
            ]
          }
        }
      }
    }
  }
}

output acrName string = acr.name
output acrLoginServer string = acr.properties.loginServer
output acrId string = acr.id
output containerAppEnvName string = containerAppEnv.name
output containerAppName string = containerApp.name
output containerAppPrincipalId string = containerApp.identity.principalId
output containerAppFqdn string = containerApp.properties.configuration.ingress.fqdn
