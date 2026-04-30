# Groundsman Bot

Starting off with exploring discord.py before turing into The Dictator that rules with an iron-fist


## Architectural Plan 

Discord Layer (discord.py/nextcord)
├── Event Handlers
│   ├── on_member_join → send onboarding (this is a discord feature which it already does here user will click an option and) will be taken to a channel where next option is --
│   └── on_interaction → route modals/buttons
├── Views (Persistent)
│   └── VerificationView (buttons: Visitor, Fan)
├── Modals
│   ├── VisitorModal (questions for visitor)
│   └── FanModal (questions for fan)
└── Thread Management
    └── Create private thread per user on submission
Business Logic Layer
├── VerificationService
│   ├── validate_answers() → word count checks
│   ├── create_thread() → opens review thread
│   └── finalize_verification() → assign roles, log, welcome
├── ReviewService
│   ├── manual_review() → dropdown UI
│   └── llm_review() → call OpenRouter
└── RoleService
    └── assign_role() based on decision
AI Layer
├── OpenRouterClient
│   ├── analyze_answers() → structured output
│   └── validate_response() → JSON schema check
└── Prompts
    ├── visitor_analysis_prompt
    └── fan_analysis_prompt
Persistence Layer (MongoDB)
├── verifications collection
│   ├── user_id, guild_id, type, answers, status, created_at
…

