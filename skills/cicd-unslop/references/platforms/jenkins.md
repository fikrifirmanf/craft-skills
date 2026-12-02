# Jenkins

> Light page: checked against documentation and this skill's audit only. Declarative pipelines assumed.

File: `Jenkinsfile`. Linter: declarative linter (`jenkins-cli declarative-linter < Jenkinsfile` or `POST /pipeline-model-converter/validate`, needs a server), this skill's audit.

| Principle | Jenkins |
|---|---|
| Reusable steps | Shared libraries pinned: `@Library('ci-lib@v1.4.2') _` (tag or SHA, never a branch); in global config, disallow "Allow default version to be overridden" for untrusted jobs. Plugins pinned and updated deliberately (`plugins.txt` with versions). |
| Agents | Docker agents with pinned images; no builds on the controller (`Number of executors: 0` on the built-in node). |
| Secrets | `withCredentials` + single-quoted `sh '... $TOKEN'` so Groovy does not interpolate the secret into the command line. Credentials scoped to folders. |
| Injection | `sh "echo ${params.NAME}"` interpolates in Groovy: use single quotes and env vars (`sh 'echo "$NAME"'` with `environment { NAME = "${params.NAME}" }`). |
| Fork PRs | Multibranch "Discover pull requests from forks: Trust" → "From users with Admin or Write permission" (untrusted PRs use the target branch's Jenkinsfile). |
| Timeouts | `options { timeout(time: 30, unit: 'MINUTES') }`. |
| One deploy at a time | `options { disableConcurrentBuilds() }` on deploy pipelines, or `lock('production')` (Lockable Resources). |
| Approvals | `input` step with `submitter` limited to a group, inside a stage that runs only on `main`. |
| Hidden failures | `catchError(buildResult: 'SUCCESS')`, `returnStatus: true` without checking it, `unstable` instead of fail on gates, `\|\| true`. |

## Skeleton
```groovy
pipeline {
  agent { docker { image 'node:22.12-slim' } }
  options {
    timeout(time: 20, unit: 'MINUTES')
    buildDiscarder(logRotator(numToKeepStr: '30'))
  }
  stages {
    stage('check') {
      steps {
        sh 'corepack enable && pnpm install --frozen-lockfile'
        sh 'pnpm lint && pnpm exec tsc --noEmit && pnpm test && pnpm build'
      }
    }
  }
}
```
