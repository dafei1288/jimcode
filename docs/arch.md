  flowchart TD
      A[用户在 Web UI 输入需求] --> B[意图分析 analyze_user_intent]
      B -->|create 或 unclear 且无项目| C[生成计划 generate_project_plan]
      B -->|deploy/redeploy| D[部署 deploy_project]
      B -->|stop| E[停止容器 stop_container]
      B -->|query| F[提示补充信息]

      G -->|用户确认| H[execute_confirmed_plan]

      H -->|intent=modify| I[modify_project_code]
      H -->|intent=create| J[generate_project_code]

      K --> L[应用补丁/新增/删除文件]
      L --> D

      J --> M[MultiAgentWorkflow.run]
      M --> N[Planner 规划]
      N --> O[Developer 生成代码]
      O --> P[文档/报告产出]
      P --> D

      D --> Q[DockerManager.build_and_run]
      Q -->|compose 存在| R[compose 构建]
      Q -->|无 compose| S[单体/全栈检测构建]
      R --> T[返回容器信息]
      S --> T
      T --> U[WebSocket deploy_success]
      U --> V[UI 预览/展示端口]