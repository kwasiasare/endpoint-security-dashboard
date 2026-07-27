// Linux App Service (Python 3.11, container-ready — swap linuxFxVersion to
// a DOCKER|<image> value when P5 containerizes this) hosting the FastAPI
// dashboard, with Entra ID Easy Auth gating all access.
@description('Location for all resources in this module.')
param location string

@description('Name prefix used to derive resource names.')
param namePrefix string

@description('App Service plan SKU name (e.g. B1, P0v3).')
param appServicePlanSku string = 'B1'

@description('Resource ID of the Log Analytics workspace the app queries.')
param logAnalyticsWorkspaceId string

@description('Application Insights connection string.')
@secure()
param appInsightsConnectionString string

@description('Entra tenant ID for Easy Auth.')
param aadTenantId string

@description('Entra app registration (client) ID used for Easy Auth (App Service authentication) — distinct from the collectors Graph app registration.')
param aadClientId string

@description('Tags applied to all resources in this module.')
param tags object = {}

var planName = '${namePrefix}-web-plan'
var webAppName = '${namePrefix}-web'
var issuer = 'https://sts.windows.net/${aadTenantId}/'

resource plan 'Microsoft.Web/serverfarms@2023-01-01' = {
  name: planName
  location: location
  tags: tags
  sku: {
    name: appServicePlanSku
  }
  properties: {
    reserved: true // Linux
  }
}

resource webApp 'Microsoft.Web/sites@2023-01-01' = {
  name: webAppName
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.11'
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      alwaysOn: true
      appCommandLine: 'uvicorn app.main:app --host 0.0.0.0 --port 8000'
      appSettings: [
        { name: 'DEMO_DATA', value: '0' }
        { name: 'LOG_ANALYTICS_WORKSPACE_ID', value: logAnalyticsWorkspaceId }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsightsConnectionString }
        { name: 'SCM_DO_BUILD_DURING_DEPLOYMENT', value: 'true' }
      ]
    }
  }
}

// Easy Auth (App Service authentication) — Entra ID only, redirect
// unauthenticated browsers to login. This is the *entire* auth
// implementation for the cloud deployment; the app itself does no
// OAuth/OIDC handling (see app/app/auth.py).
resource easyAuth 'Microsoft.Web/sites/config@2023-01-01' = {
  parent: webApp
  name: 'authsettingsV2'
  properties: {
    globalValidation: {
      requireAuthentication: true
      unauthenticatedClientAction: 'RedirectToLoginPage'
      redirectToProvider: 'azureactivedirectory'
    }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: aadClientId
          openIdIssuer: issuer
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
    login: {
      tokenStore: {
        enabled: true
      }
    }
  }
}

// Preview slot for dev-branch validation — per the program's standing rule,
// dev environments are a platform preview slot on this same resource, never
// a separate resource group. Deployed only when `deployPreviewSlot` is true
// (kept off by default to avoid doubling App Service cost on every deploy).
@description('Whether to provision the "preview" deployment slot used for dev-branch validation.')
param deployPreviewSlot bool = false

resource previewSlot 'Microsoft.Web/sites/slots@2023-01-01' = if (deployPreviewSlot) {
  parent: webApp
  name: 'preview'
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.11'
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      appCommandLine: 'uvicorn app.main:app --host 0.0.0.0 --port 8000'
      appSettings: [
        { name: 'DEMO_DATA', value: '1' } // preview slot defaults to demo data until wired to a dev workspace
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsightsConnectionString }
        { name: 'SCM_DO_BUILD_DURING_DEPLOYMENT', value: 'true' }
      ]
    }
  }
}

output webAppName string = webApp.name
output webAppPrincipalId string = webApp.identity.principalId
output defaultHostName string = webApp.properties.defaultHostName
