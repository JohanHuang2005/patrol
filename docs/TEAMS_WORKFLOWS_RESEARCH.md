# Microsoft Teams Workflows 调研：Auto Experiment 通知渠道

调研日期：2026-08-12
范围：只讨论 Auto Experiment 与 Microsoft Teams Workflows/Power Automate 的通知链路，不讨论 Codex 的唤醒实现。资料仅采用微软官方文档。

## 结论

Teams Workflows 可以可靠地承担“把 Auto Experiment 事件通知给人”的职责，但不应成为实验事件的唯一存储，也不应默认承担 Codex 回调。

第一版最小方案是：

```text
Auto Experiment durable event/outbox
  -> POST Teams webhook URL
  -> Teams Workflow
  -> Post card/message to one standard or shared channel
```

这样只使用标准 Teams connector。微软明确说明 Teams webhook 模板不需要 Premium license；Teams connector 在 Power Automate 中属于 Standard connector。[Send messages in Teams using incoming webhooks](https://support.microsoft.com/en-us/workflows/send-messages-in-teams-using-incoming-webhooks)、[Microsoft Teams connector](https://learn.microsoft.com/en-us/connectors/teams/)

如果要求用户在 Teams 中点击按钮后反向调用外部服务，则会增加 Adaptive Card 响应、出站 HTTP、Premium license、DLP 和公网入口等约束。它应作为可选的第二阶段，而不是通知第一版的前置条件。

## 1. 权限、身份验证与所有权

### 1.1 Teams 与 Power Platform 管理权限

- Teams 管理员必须允许用户使用 **Workflows** app；Teams connector 的发消息/Adaptive Card 操作要求该 app 可用且在 Teams admin center 中为 `Allow`。[Microsoft Teams connector: known limitations](https://learn.microsoft.com/en-us/connectors/teams/)
- 租户可能使用新的 app-centric management，也可能仍使用 app permission policies。两者都能按用户或组允许/阻止 Workflows app；策略变化可能最多需要 24 小时生效。[Overview of app policies](https://learn.microsoft.com/en-us/microsoftteams/app-policies)、[Manage Teams with policies](https://learn.microsoft.com/en-ca/microsoftteams/manage-teams-with-policies)
- 从 Teams 的 Workflows app 创建的 flow **总是创建在组织的 default environment**，并且 Teams 内的 Workflows app 只显示 default environment 的 flow。[Create flows in Microsoft Teams](https://learn.microsoft.com/en-us/power-automate/teams/teams-app-create)
- default environment 默认面向整个租户的个人生产力场景。若改在 non-default environment 部署，维护者需要成为该环境成员并获得合适角色；导入非 solution flow 需要 `Environment Maker`。non-default environment 中用户不会像 default environment 那样自动获得 Environment Maker。[Power Platform environments overview](https://learn.microsoft.com/en-us/power-platform/admin/environments-overview)、[Export and import a non-solution flow](https://learn.microsoft.com/en-us/power-automate/export-import-flow-non-solution)、[Share a cloud flow](https://learn.microsoft.com/en-us/power-automate/create-team-flows)

### 1.2 Auto Experiment 调用 webhook 的三种认证模式

`When a Teams webhook request is received` 支持且只支持 `POST`，认证有三档：[Microsoft Teams webhook trigger](https://learn.microsoft.com/en-us/connectors/teams/)

| 模式 | Auto Experiment 需要什么 | 风险/适用场景 |
| --- | --- | --- |
| `Anyone` | 只需完整 webhook URL；请求中不能再带认证 token，否则该 trigger 会失败 | 最容易部署；URL 泄漏即可能被调用，因此必须把完整 URL 当作 secret |
| `Any user in my tenant` | 带 Microsoft Entra bearer token | 不能拿普通匿名脚本直接调用；需要可交互用户或非交互身份获得正确 audience 的 token |
| `Specific users in my tenant` | 同上，且 token 的 `oid` 必须在 allowlist；官方允许填写 service principal object ID | 权限最小，适合生产，但需 Entra app/service principal、凭据和 token 获取流程 |

认证 token 必须包含正确的 `aud`、`iss`、`tid`；限制特定调用者时还要求 `oid`。公共云 audience 为 `https://service.flow.microsoft.com/`，GCC、GCCH、China 和 DoD 使用不同 audience。微软同时注明该认证能力仍在逐区域推出，因此必须在实际租户中验证。[Add OAuth authentication for HTTP request triggers](https://learn.microsoft.com/en-za/power-automate/oauth-authentication)

建议：

1. 快速试点可使用 `Anyone`，但 URL 只放在 Auto Experiment 的 secret 配置中，不写仓库、不写事件、不打印日志。
2. 正式运行优先试点 `Specific users in my tenant + service principal object ID`。官方文档确认允许这种身份，但没有完整给出该 Teams trigger 的 app registration、admin consent 和 client-credentials 端到端配置，因此这部分必须用本租户做一次真实 token 测试后才能宣称可用。
3. 如果 URL 泄漏或需要例行轮换，微软为 HTTP-trigger flow 提供 SAS key 重建方法；只有实际 URL 含 `sig=` 时才按该流程处理，轮换后必须同步更新 Auto Experiment 的 secret。[Regenerate the SAS key used in HTTP trigger flows](https://learn.microsoft.com/en-za/power-automate/regenerate-sas-key)

### 1.3 Workflow 所有者和 Teams connection

Workflows 归属于具体用户，而不是 Team 或 Channel；没有 co-owner 时，用户离开会造成 orphan flow。[Create and send messages: Workflows limitations](https://learn.microsoft.com/en-us/microsoftteams/platform/webhooks-and-connectors/how-to/connectors-using)

即使还有活跃 co-owner，flow 中属于离职用户的 embedded/active connection 仍可能失败。Teams 模板也明确要求用一个账号完成认证，flow 通过这个账号向目标 chat/channel 发消息。[Share a cloud flow](https://learn.microsoft.com/en-us/power-automate/create-team-flows)、[Create incoming webhooks with Workflows](https://support.microsoft.com/en-US/teams/apps-service/create-incoming-webhooks-with-workflows-for-microsoft-teams)

最低运维要求：

- 创建后立即加入至少一名来自同一环境的 co-owner。
- 明确记录 flow 的 primary owner、co-owner、Teams connection 所属账号和到期/离职交接人。
- 定期测试连接；“存在 co-owner”不等于“原 owner 的 Teams connection 自动迁移”。
- 管理员可在 Power Platform admin center 或 PowerShell 中为 orphan flow 指派新 co-owner；非 solution-aware flow 的原地 primary-owner 变更有限，solution-aware flow 更容易变更 owner。[Manage orphaned flows](https://learn.microsoft.com/mt-mt/troubleshoot/power-platform/power-automate/flow-management/manage-orphan-flow-when-owner-leaves-org)、[Share a cloud flow](https://learn.microsoft.com/en-us/power-automate/create-team-flows)

### 1.4 License

- 只使用 webhook trigger + Teams 发消息模板时，微软明确说明不需要 Premium；Microsoft 365 seeded rights 可以创建/运行使用 Standard connectors 的 cloud flow。[Send messages in Teams using incoming webhooks](https://support.microsoft.com/en-us/workflows/send-messages-in-teams-using-incoming-webhooks)、[Power Automate seeded licenses](https://learn.microsoft.com/en-sg/power-platform/admin/power-automate-licensing/deep-dive-on-specific-license)
- 一旦 flow 使用 Premium connector，license 规则改变。自动化 flow 通常按 owner 的 license context 运行；Premium connector 通常要求 owner 有 Power Automate Premium 或给 flow 分配 Process license。[Power Automate licensing FAQ](https://learn.microsoft.com/en-us/power-platform/admin/power-automate-licensing/faqs)
- `HTTP with Microsoft Entra ID` connector 在 Power Automate 中明确属于 Premium。[HTTP with Microsoft Entra ID connector](https://learn.microsoft.com/en-us/connectors/webcontents/)

因此第一版不应为了通知反向调用外部系统而加入 HTTP action。

## 2. 部署方式

### 2.1 第一版：直接在 Teams 中创建

步骤只有：允许 Workflows app -> 在目标标准/共享频道选择 incoming-webhook template -> 选择认证模式 -> 认证 Teams connection -> 保存并复制 URL -> 配置 co-owner -> 从 Auto Experiment 发送一条测试事件。[Microsoft 支持文档](https://support.microsoft.com/en-us/workflows/send-messages-in-teams-using-incoming-webhooks)

优点是最少配置、无 Premium；缺点是固定落在 default environment，依赖用户 ownership/connection，且没有成熟 ALM。对于当前“先验证通知是否有用”的目标，这是合适的取舍。

### 2.2 后续生产化：Power Automate portal + solution-aware flow

如果它成为关键基础设施，才考虑在专用 production environment 内用 solution-aware flow 管理。solution 可以携带 flow、connection references 和 environment variables，在 dev/test/prod 环境间导入；connection references 将 flow 逻辑与具体连接分开。[Benefits of solution-aware cloud flows](https://learn.microsoft.com/en-us/power-automate/guidance/coding-guidelines/understand-benefits-solution-aware-flows)、[Export a solution](https://learn.microsoft.com/ga-ie/power-automate/export-flow-solution)

代价是需要 Dataverse/环境角色、导入时重新绑定 connection，并且该 flow 不会在 Teams Workflows app 的非 default 环境视图中出现，日常管理要转到 Power Automate portal。导入到新环境会创建新的 workflow 实例；其 callback URL 是否变化、Teams webhook trigger 在目标 non-default environment 是否完整可用，应列为部署验收测试，不能只靠导入成功判断。

当前不建议第一版直接引入 solution/多环境部署。

## 3. 环境差异

### 3.1 商业云、China、政府云

| 环境 | 已确认情况 |
| --- | --- |
| Microsoft 365 商业云 | Teams connector 是 Power Automate Standard connector；Workflows app 可用但需管理员允许 |
| China Cloud operated by 21Vianet | Teams connector 官方标为不可用于该 Power Automate 区域 |
| GCC/GCCH/DoD | Workflows app 安装文档称其不适用于 Microsoft 365 Government tenants；Teams connector 文档又描述了一些 Government 行为，例如 Flow Bot poster 不可用但可改用 User poster，并明确部分 trigger 不支持 sovereign clouds |

来源：[Microsoft Teams connector availability and limitations](https://learn.microsoft.com/en-us/connectors/teams/)、[Install the Workflows app in Microsoft Teams](https://learn.microsoft.com/mt-mt/power-automate/teams/install-teams-app)

政府云资料存在“Teams 内 Workflows app 不可用”与“Power Automate Teams connector 的部分操作有政府云降级行为”两层说明。这可能意味着 Teams 内 UI 与 Power Automate portal/connector 的可用面不同；官方资料没有明确保证本次 incoming webhook trigger + post action 组合在 GCC/GCCH/DoD 的端到端可用性。必须在目标政府租户实测，不能由 audience 值存在推断功能可用。

### 3.2 Default 与 non-default environment

- Teams 内创建和显示的 flow 固定在 default environment。
- default environment 面向全租户个人生产力，不适合天然假设为强隔离生产环境。
- non-default environment 可以用 security group 控制环境成员，但用户还需要正确的 license/角色；default environment 不能按当前官方建议绑定 security group。[Control user access to environments](https://learn.microsoft.com/en-us/power-platform/admin/control-user-access)
- 用户级 Power Automate license 是 tenant-level，不需要为每个 dev/test/prod environment 重买一次；但 connector、角色和 DLP 会因环境不同而不同。[Power Automate licensing FAQ](https://learn.microsoft.com/en-us/power-platform/admin/power-automate-licensing/faqs)

### 3.3 频道差异

- Workflows app 和 Teams connector 当前不支持向 private channel 发布消息/卡片。[Use Workflows from chats or channels](https://support.microsoft.com/en-US/Workflows/use-workflows-from-chats-or-channels-in-teams)、[Microsoft Teams connector](https://learn.microsoft.com/en-us/connectors/teams/)
- shared channel 支持 Flow Bot 发帖；private channel 的 Flow Bot 支持仍在开发。使用 User poster 时依赖该 connection 用户对目标频道的实际权限。[Create and send messages](https://learn.microsoft.com/en-us/microsoftteams/platform/webhooks-and-connectors/how-to/connectors-using)
- chat webhook template 可能因组织类型而不可用，需联系租户管理员确认。[Create incoming webhooks with Workflows](https://support.microsoft.com/en-US/teams/apps-service/create-incoming-webhooks-with-workflows-for-microsoft-teams)

### 3.4 DLP/connector policy

Power Platform 管理员可按 tenant 或 environment 应用 data policies。传统 DLP 会把 connector 分到 Business、Non-business、Blocked，同一个 flow 不能混用不同数据组；新 Advanced Connector Policies 可按 allowlist 和 action 粒度限制 connector。违规 flow 可能被 suspended/quarantined，连接或 action 在运行时失败。[Manage data policies](https://learn.microsoft.com/en-us/power-platform/admin/prevent-data-loss)、[Data policies](https://learn.microsoft.com/en-us/power-platform/admin/wp-data-loss-prevention)、[Advanced connector policies](https://learn.microsoft.com/en-us/power-platform/admin/advanced-connector-policies)

这意味着：仅 Teams connector 的通知 flow 最容易通过治理；加入 HTTP connector 后，必须确认 Teams 与 HTTP 被允许在同一个 environment/同一个 flow 中组合。策略变化的完整生效最坏可到 24 小时，不应把“刚改过但暂时还能跑”当作合规证明。

## 4. 反向 HTTP 与 Adaptive Card 的边界

仅做通知时，Teams Workflow 不需要任何出站 HTTP。

如果将来需要“人在 Teams 点击后调用外部 Bridge”：

1. flow 自己生成 `Post adaptive card and wait for a response`；
2. 用户响应后，flow 再使用安全的 HTTP action 调 Bridge；
3. Bridge 必须是 Power Automate 云服务可访问的 HTTPS endpoint，并独立验证 Entra token 或其他强认证；
4. 为 HTTP action 配置有界的指数退避和明确失败分支。

不能简单地把一个带按钮的 card 原样塞进 incoming webhook payload：Teams webhook trigger 官方明确说不支持 actionable messages；Workflows 对 Message Card 的 button rendering 也明确不支持。[Microsoft Teams webhook trigger](https://learn.microsoft.com/en-us/connectors/teams/)、[Create and send messages](https://learn.microsoft.com/en-us/microsoftteams/platform/webhooks-and-connectors/how-to/connectors-using)

`Post adaptive card and wait for a response` 还受 Teams connection、用户身份和卡片支持范围影响；随后使用 `HTTP with Microsoft Entra ID` 会进入 Premium 与 DLP 范畴。出站同步 HTTP 的平台超时是 120 秒，适合“提交事件并立即应答”，不适合等待 Codex 完成长任务。[Power Automate limits](https://learn.microsoft.com/en-us/power-automate/limits-and-config)

## 5. 可靠性限制与最低防护

### 已确认的平台限制

- Teams 发消息/卡片约有 28 KB 大小限制；通知应只放 event id、状态、短摘要和报告链接/精确路径，不传完整日志。[Microsoft Teams connector](https://learn.microsoft.com/en-us/connectors/teams/)
- M365/低性能档 cloud flow 的默认 action retry 最多两次、指数增加；平台支持自定义 retry policy，但仍应由 Auto Experiment 保留原始事件。[Power Automate limits](https://learn.microsoft.com/en-us/power-automate/limits-and-config)
- cloud-flow run history 默认保留 30 天。连续错误 14 天可能被关闭；无 trigger 活动 90 天的非 Premium flow 可能被关闭；持续 throttling 14 天也可能被关闭。[Power Automate limits](https://learn.microsoft.com/en-us/power-automate/limits-and-config)
- Power Automate 的失败邮件不是可靠监控：并非所有失败都会发邮件，同一个 flow 的 per-run failure alert 发出后有 28 天 cooldown，而且通知只发给 owner/co-owner，不发给环境/租户管理员。[Understand flow failure notifications](https://learn.microsoft.com/en-us/power-automate/understand-flow-failure-notifications)

### Auto Experiment 侧必须保留的最小机制

- 先持久化事件，再调用 Teams；Teams 只是投影，不是事实来源。
- 每个通知有稳定 `event_id`；超时/网络错误/429/5xx 只做有界指数退避。
- 接受“至少一次通知，偶尔重复”，不要为了 Teams 做一个额外的跨系统 exactly-once 数据库。消息中显示 `event_id`，人和后续系统都可去重。
- webhook URL/Entra credential 作为 secret；payload 不包含数据集内容、token、远程凭据或大段日志。
- 建立一个很小的定期 smoke test，确保 flow 仍为 On、Teams connection 有效、目标频道仍存在且 owner/co-owner 有权限。不能只依赖 Power Automate 自带失败邮件。

## 6. 部署前必须由实际租户确认的未知项

1. Workflows app 是否对目标用户/组开放，租户当前使用 app-centric management 还是旧 app permission policy。
2. 目标是商业云、China、GCC、GCCH 还是 DoD；政府云必须实际验证完整 trigger + post 组合。
3. 目标频道是 standard、shared 还是 private；private 当前应直接判定不支持。
4. default environment 上适用的全部 DLP/advanced connector policies。
5. owner、co-owner 和 Teams connection 使用哪个稳定组织账号，以及人员离职时的连接交接流程。
6. `Specific users + service principal` 是否已在该区域 rollout，Auto Experiment 能否为正确 Flow audience 获得 token。
7. 是否真的需要 Teams -> 外部 Bridge 回调；若需要，再确认 Power Automate Premium/Process license、HTTP connector 的 DLP 许可和 Bridge 的公网认证方案。

## 建议的第一版验收

仅验收一个商业云、default environment、standard/shared channel 的单向通知 flow：

1. 管理员允许 Workflows app；创建 webhook template。
2. 加 co-owner，并记录 Teams connection owner。
3. Auto Experiment 从 secret 读取 webhook URL，发送一个不超过 2 KB 的测试事件。
4. 验证正常事件、重复 event id、临时网络失败后的重试、URL 错误、owner 权限被撤销五种情况。
5. 确认 Auto Experiment 的 durable event 不因 Teams 失败而丢失或改变实验状态。

通过后再决定是否引入 OAuth service principal，以及是否值得增加 Teams 人工按钮和出站 HTTP。这样能先证明 Teams 通知本身有价值，同时避免把 license、DLP 和公网 Bridge 提前耦合进第一版。
