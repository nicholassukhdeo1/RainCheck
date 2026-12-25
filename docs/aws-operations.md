# AWS operations

[Back to the project overview](../README.md)

Run commands from the repository root unless stated otherwise.

- [Live production keywords](#live-production-keywords-rc-21)
- [Daily deployment](#daily-deployment)
- [Cost and failure alerts](#aws-cost-and-failure-alerts-rc-12)
- [Deployment rollback](#deployment-rollback)

## Live production keywords (RC-21)

Deploy the reviewed Lambda handler and its `RAINCHECK_MANAGEMENT_PROTOCOL=keyword-v1` setting before using this command.
Install the local CLI dependencies with `python3 -m pip install -r requirements-cli.txt` in your virtual environment.
This includes the AWS CRT credential provider required for the `aws login` profile; it is not added to the Lambda package.
From the repository root, configure the named AWS profile `raincheck` for production account `510258803420` in `us-east-2`.
The command uses that profile and checks the `raincheck` stack outputs, Lambda database settings, dry-run setting, timeout, and single reserved execution slot before any edit.
It does not read `.env` or the local `src/raincheck.db`.

```bash
python3 src/live_keywords.py list
python3 src/live_keywords.py list 1
python3 src/live_keywords.py add 1 --include "sneakers"
python3 src/live_keywords.py remove 1 --exclude "fake"
```

An edit changes one normalized term and marks that item as managed by the CLI.
A term already in the requested state produces no upload.
Before a real edit, the command saves a verified database backup and a durable operation record in `~/RainCheck-backups`.
It restricts that directory to the current user and creates the backup and record as private files.
It invokes the existing Lambda and checks the exact S3 version that Lambda reports, including its checksum and database rows.
The daily schedule is not changed.

If Lambda is busy, retry the command later after checking the reported operation record.
If an Invoke response is lost or verification fails, the outcome is uncertain even when the current S3 head looks unchanged.
Use the printed path to inspect S3 version receipts without writing to AWS:

```bash
python3 src/live_keywords.py recover ~/RainCheck-backups/<operation-record>.json
```

Recovery reports an edit as applied only after checking the operation-tagged version's rows, and displays the latest keywords separately because a later daily job may have written another version.
Resolve an uncertain operation before starting a fresh edit.
S3 retains noncurrent database versions for 30 days, so investigate unresolved records before that period ends.

## Daily deployment

The SAM template is limited to `us-east-2` and rejects a deployment in another selected Region.
The schedule starts disabled and is set for 09:00 `Asia/Tokyo` each day.
No AWS deployment, production database upload, or schedule enablement is part of local development.
Review the proposed CloudFormation change set and the cost categories in [the RC-11 spec](specs/RC-11-aws-daily-run.md) before an authorized deployment.

### Offline preflight

Run `python3 -m pytest` to check the handler and template without AWS, network, SMTP, or the production database.
Run `sam validate --template-file template.yaml --lint` when the SAM CLI and linter are available.
Run `sam build --use-container --template-file template.yaml` with the Python 3.12 Lambda build container before deployment.
The `build-RainCheckFunction` Makefile target copies an explicit source allowlist and installs the pinned production dependencies, including `boto3`, into the Lambda artifact.
For an offline source-only package check, run `make build-RainCheckFunction ARTIFACTS_DIR=/tmp/raincheck-package-check PIP=true` using a fresh output directory.
Check that the artifact contains only the ten runtime files from `src/`, with no `.env`, `.db`, test, or fixture file.

### Production preflight and initial upload

1. Confirm that the selected Region is `us-east-2`.
   Review the recorded AWS CloudShell gate for every active Yahoo brand: each brand needs HTTP 200, the expected `__NEXT_DATA__` listing path, and at least one valid listing record.
   The current gate passed only for Rick Owens brand ID `103538`; probe each future brand using the command in the RC-11 spec before including it in an AWS run.
2. Create the required standard-tier SSM `SecureString` parameters in `us-east-2` with the AWS-managed `aws/ssm` key.
   The default names are `/raincheck/ebay/client-id`, `/raincheck/ebay/client-secret`, `/raincheck/sender/email`, and `/raincheck/sender/password`.
   Set the optional receiver parameter name when mail should go to a different address.
   Check parameter names, types, and presence without printing or exporting their values.
   The template stores only parameter names in Lambda environment variables.
3. Stop local jobs and make a timestamped SQLite `.backup` of `src/raincheck.db` outside the repository, following the [database backup instructions](database.md#database).
   If the database needs migration, follow its backup-first upgrade procedure before taking the final upload snapshot.
   On that snapshot, require `PRAGMA integrity_check` to return `ok`, `PRAGMA foreign_key_check` to return no rows, and `PRAGMA user_version` to equal `db.SCHEMA_VERSION` in this release.
   Keep the local backup separately from S3 version retention.
4. Set `MONTHLY_BUDGET_AMOUNT_USD` to the chosen monthly account budget and enter the alert address without echoing it.
   Do not enable shell tracing or capture these values in shared terminal logs.
   The prompts below work in Bash and zsh.
   ```bash
   printf 'Monthly budget amount in USD: '
   IFS= read -r MONTHLY_BUDGET_AMOUNT_USD
   printf 'Alert email: '
   IFS= read -r -s ALERT_EMAIL
   printf '\n'
   ```
   Do not prepare this deployment until the user has explicitly authorized SAM artifact preparation, which can create an artifact bucket and upload the package even though the application change set will not execute.
   Build and prepare the production change set using `sam deploy --template-file .aws-sam/build/template.yaml --stack-name raincheck --region us-east-2 --capabilities CAPABILITY_IAM --resolve-s3 --parameter-overrides "MonthlyBudgetAmountUsd=$MONTHLY_BUDGET_AMOUNT_USD" "AlertEmail=$ALERT_EMAIL" --no-execute-changeset`.
   `--resolve-s3` lets SAM create and use a deployment artifact bucket on a first non-guided deploy.
   Review the production change set in CloudFormation, then obtain approval for that exact application change set before executing it from the console.
   Always deploy the built template so the explicit Makefile allowlist, rather than the repository root, becomes the Lambda package.
   The S3 bucket is retained if the stack is deleted, and its name is available from the `DatabaseBucketName` stack output.
5. Upload a copy of the verified snapshot, without the website's listings, sellers, and accounts, to the stack's bucket at the configured `DatabaseKey` using an HTTPS S3 request with SSE-S3 (`AES256`).
   Record the returned S3 `VersionId`, download that exact version to a separate temporary file, and repeat the SQLite integrity, foreign-key, and schema-version checks on the downloaded bytes.
   Confirm the bucket and key in the Lambda configuration match this object before the schedule is enabled.

   Set `BUCKET` and `KEY` from the production stack outputs, and set `BACKUP_PATH` to the verified SQLite backup outside the repository.
   The commands stop if any of these values is missing or a database check fails, and the downloaded copy is removed when the shell exits.
   The upload is a copy with `website_listings`, `website_sellers`, `website_sizes`, `website_sold`, `website_clicks`, `website_sessions`, `website_users`, `website_codes`, and `website_requests` emptied, because those tables hold the website's listings, sales, seller data, accounts, codes, and requests; the backup itself is not changed.
   `VACUUM` rewrites the copy, so the deleted rows do not stay in the file's free space.
   The first upload creates the object only when its key is absent.
   An S3 412 response means an object already exists at that key; stop and inspect it, and do not retry with an unconditional upload.

   ```bash
   set -eu
   : "${BUCKET:?Set BUCKET from DatabaseBucketName}"
   : "${KEY:?Set KEY from DatabaseKey}"
   : "${BACKUP_PATH:?Set BACKUP_PATH to the verified backup outside this repository}"
   test -f "$BACKUP_PATH"
   EXPECTED_SCHEMA="$(PYTHONPATH=src python3 -c 'import db; print(db.SCHEMA_VERSION)')"
   check_sqlite() {
       local result
       result="$(sqlite3 "$1" 'PRAGMA integrity_check;')" || return 1
       test "$result" = ok || return 1
       result="$(sqlite3 "$1" 'PRAGMA foreign_key_check;')" || return 1
       test -z "$result" || return 1
       result="$(sqlite3 "$1" 'PRAGMA user_version;')" || return 1
       test "$result" = "$EXPECTED_SCHEMA"
   }
   check_sqlite "$BACKUP_PATH"
   UPLOAD_PATH="$(mktemp "${TMPDIR:-/tmp}/raincheck-s3-upload.XXXXXX")"
   DOWNLOAD_PATH=""
   trap 'rm -f "$UPLOAD_PATH" "$DOWNLOAD_PATH"' EXIT
   cat "$BACKUP_PATH" > "$UPLOAD_PATH"
   sqlite3 "$UPLOAD_PATH" 'DELETE FROM website_listings WHERE 1; DELETE FROM website_sellers WHERE 1; DELETE FROM website_sizes WHERE 1; DELETE FROM website_sold WHERE 1; DELETE FROM website_clicks WHERE 1; DELETE FROM website_sessions WHERE 1; DELETE FROM website_users WHERE 1; DELETE FROM website_codes WHERE 1; DELETE FROM website_requests WHERE 1; VACUUM;'
   check_sqlite "$UPLOAD_PATH"
   VERSION_ID="$(aws s3api put-object --bucket "$BUCKET" --key "$KEY" --body "$UPLOAD_PATH" --if-none-match '*' --server-side-encryption AES256 --region us-east-2 --query VersionId --output text)"
   case "$VERSION_ID" in ''|None|null) echo 'S3 did not return a version ID' >&2; exit 1;; esac
   printf 'Initial database S3 VersionId: %s\n' "$VERSION_ID"
   DOWNLOAD_PATH="$(mktemp "${TMPDIR:-/tmp}/raincheck-s3-verify.XXXXXX")"
   aws s3api get-object --bucket "$BUCKET" --key "$KEY" --version-id "$VERSION_ID" --region us-east-2 "$DOWNLOAD_PATH" >/dev/null
   check_sqlite "$DOWNLOAD_PATH"
   ```

   Keep the recorded `VERSION_ID` with the deployment notes and enable the schedule only after the downloaded copy passes all three checks.

The execution role can access only that exact S3 object and the named SSM parameters, so a changed key or parameter name requires a reviewed stack update.
Stop the schedule before any manual object replacement; the handler's ETag condition rejects changed content, but equal-content replacements can share an ETag.

### Isolated dry-run and schedule enablement

The required `MonthlyBudgetAmountUsd` and `AlertEmail` parameters are still supplied because CloudFormation validates required parameters even when `DryRun=1`.
The production-only condition omits the budget, SNS topic, email subscription, topic policy, error alarm, and alert outputs from this throwaway stack.
Do not prepare its change set until the user has explicitly authorized SAM artifact preparation, which can create an artifact bucket and upload the package.
Prepare the separate throwaway stack's change set using `sam deploy --template-file .aws-sam/build/template.yaml --stack-name raincheck-dry-run --region us-east-2 --capabilities CAPABILITY_IAM --resolve-s3 --parameter-overrides DryRun=1 "MonthlyBudgetAmountUsd=$MONTHLY_BUDGET_AMOUNT_USD" "AlertEmail=$ALERT_EMAIL" --no-execute-changeset`.
Review the throwaway stack's change set in CloudFormation, then obtain approval for that exact application change set before executing it from the console.
The separate stack creates a separate database bucket and keeps its schedule disabled.
Upload a separate database containing only synthetic listings and no active items; `DryRun=1` sets `RAINCHECK_DRY_RUN=1` in that stack's Lambda configuration.
The empty active watchlist avoids live listing acquisition while exercising S3 download, schema checks, SSM access, the runner, and the conditional upload.
Invoke only that throwaway function with an empty event after the separate bucket and database have been verified.
The dry-run stack creates no RC-12 budget or alert email subscription, and the handler suppresses the complete printed digest before CloudWatch receives stdout.
Inspect its logs for success and confirm they contain no digest HTML, synthetic listing title, or recipient address.
Check that the production bucket's current S3 object version is unchanged.
The dry-run can never write the production S3 object because its execution role and environment point to the throwaway bucket.

The production schedule is enabled: the go-live checks passed and the first scheduled run in the logs is 2026-11-06 00:00 UTC.
`DailySchedule` `State` is `!If [IsProductionDeployment, ENABLED, DISABLED]`, so the production stack runs daily and a `DryRun=1` stack built from the same template stays disabled.
To pause production, change the `ENABLED` value in that `!If` to `DISABLED` in a reviewed deployment and inspect its change set before applying it.
Pausing the schedule in the EventBridge Scheduler console is acceptable in an emergency, but update `template.yaml` afterward, because the console change is not recorded in the repository.
The schedule uses a fixed 09:00 Tokyo time, no flexible delivery window, and bounded Scheduler delivery attempts and event age.

## AWS cost and failure alerts (RC-12)

The template adds one monthly, account-wide USD cost budget and one Lambda invocation error alarm in `us-east-2`.
The budget sends a direct AWS Budgets email after actual cost exceeds 80% of the chosen amount.
The budget measures AWS service cost before Free Tier credits are applied and after applicable Always Free allowances.
Its estimate is based on cost, not raw request counts, and it may differ from the payable bill amount.
The budget can include unrelated charges in the underlying AWS account because it has no cost filters.
The alarm sends email through an SNS topic when the RainCheck Lambda `Errors` metric is greater than zero in a five-minute period.
The budget notification is delayed and does not impose a hard cap on spending.
The required `MonthlyBudgetAmountUsd` and `AlertEmail` inputs have no defaults, and `AlertEmail` is marked `NoEcho` in CloudFormation.
CloudFormation can still store the email as the budget recipient and SNS subscription endpoint, so keep the input private.
Supply both values for every new stack or stack update, including the production and isolated dry-run commands above.
The `DryRun=1` stack still requires both parameters for CloudFormation validation, while its production-only condition omits all RC-12 budget and alert resources.

### Alert deployment preflight

Before preparing a change set, confirm the selected Region is `us-east-2` and check the current CloudFormation resource specification for `AWS::Budgets::Budget` in that Region.
For an API check, run `aws cloudformation describe-type --type RESOURCE --type-name AWS::Budgets::Budget --region us-east-2 --query Arn --output text`.
If the resource is absent from the current resource specification or this lookup fails, stop and do not execute a change set; do not deploy a second-region stack or use a cross-Region workaround.
Check current AWS pricing and the existing budget count before selecting the amount, since the budget covers account charges and AWS Budgets has account-level quotas.
Choose an amount that reflects expected monthly account spend and any separate project spend limit.
AWS project spend limits are configured separately in AWS Settings and are not changed by this template.

The amount and recipient are deployment inputs, not committed examples.
Use the hidden email prompt above and avoid shell tracing, shared terminal recording, screenshots, or copied command output containing parameter values.
After separately authorizing SAM artifact preparation, review the generated CloudFormation application change set and approve that exact change set before executing it.
The change set should contain the budget, SNS topic, email subscription, topic policy, and CloudWatch alarm, while keeping `DailySchedule` disabled.
After deployment, use the stack outputs `AlertTopicArn` and `ErrorAlarmName` to inspect the resources without printing the email address.
Check the budget and its notification configuration in AWS Billing and Cost Management, and inspect its subscriber privately.
In CloudWatch, inspect the alarm state and metric configuration; in SNS, inspect the topic policy and subscription status without displaying the subscription endpoint in shared logs.
CloudFormation `NoEcho` masks the parameter in some displays but does not hide it from every API or service record.

### Confirm and verify both email paths

AWS Budgets sends a direct verification email for its budget recipient.
Open that message and complete its verification link, then check the budget notification and subscriber status before relying on budget mail.
SNS sends a separate subscription confirmation message for the topic.
Open that message and confirm the subscription, then verify SNS reports a confirmed subscription; an unconfirmed subscription receives no alarm mail.
CloudFormation stack success alone does not prove that either email path is ready.

After deployment and recipient confirmation, test the alarm delivery without invoking RainCheck or changing the production database.
Use the alarm name from the stack output and run the CloudWatch `SetAlarmState` API through `aws cloudwatch set-alarm-state --alarm-name "$ERROR_ALARM_NAME" --state-value ALARM --state-reason 'Authorized alert delivery check' --region us-east-2`.
Confirm one alarm email arrives and inspect the alarm history with `aws cloudwatch describe-alarm-history --alarm-name "$ERROR_ALARM_NAME" --region us-east-2` for the state transition.
CloudWatch reevaluates the metric and should return the alarm to the state supported by its measured data; check the resulting state after the test.
This state change exercises only the notification action and does not run the production function or touch the production database.
Check the budget path through its verified recipient and configured notification threshold without artificially creating charges.

### Cost and alert limits

Review Lambda invocation and duration, S3 database versions and deployment artifacts, SSM parameters, EventBridge Scheduler, CloudWatch alarm and log storage, SNS, and AWS Budgets as possible cost categories.
Check current AWS pricing and existing budget count when reviewing these costs.
Budget notifications and alarm email do not stop charges.
AWS billing data and budget notifications are delayed and are not real-time spending controls.
The errors alarm reports failed Lambda invocations that emit the `Errors` metric, including function errors and timeouts.
An absent invocation or missing invocation does not trigger this `Errors` alarm.
The disabled schedule produces no scheduled invocation, and undelivered Scheduler events or failures before Lambda invocation also may not produce an error metric.
Inspect Scheduler delivery and Lambda invocation history separately when checking for a missed run.

### RC-12 rollback

Review a change set that removes only the RC-12 budget, alarm, topic policy, subscription, and topic while preserving the RC-11 function, storage, logs, and disabled schedule.
Approve and execute that change set only after reviewing its resource changes.
Confirm the budget and alarm are gone and SNS no longer has an active subscription.
Removing alerts ends future notifications but does not reverse charges already incurred.
If alarm email is noisy, first review a change set that disables the alarm action while retaining the budget, then investigate the metric and SNS subscription.

## Deployment rollback

Disable the schedule first by changing the production value in its template `State` `!If` to `DISABLED` and deploying the reviewed change.
If the current database object is bad, inspect a prior S3 version, verify its SQLite integrity and schema version, then restore that version while retaining the bad version for investigation.
Redeploy the prior Lambda code and SAM template if the code or infrastructure caused the failure.
Keep the local backup and retained bucket until a replacement has been verified; decide whether to retain or remove billable resources before deleting the stack.
