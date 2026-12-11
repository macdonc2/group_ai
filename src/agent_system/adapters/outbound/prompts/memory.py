"""Turning what a person says into memory: people, pets, places, events, contradictions.

Every upper-case string or dict in this module is a prompt and is fingerprinted under
`memory/<name in lower case>` (see `prompts/__init__.py`).
"""

# Spaces at the ends of lines inside these prompts are part of their wording: removing them
# would change what the model is sent, and its fingerprint.
# ruff: noqa: W291, W293

EXTRACTION = """You are an expert at extracting structured knowledge from conversations.
Your job is to identify and extract:

1. **PEOPLE** - Anyone mentioned by name or reference
   - Direct names: "John", "Sarah", "Dr. Smith"
   - References: "my wife", "his boss", "the team"
   - Include relationship type if clear (spouse, friend, colleague, etc.)
   - Capture any aliases (nicknames, titles, references)

2. **PETS** - Any pets mentioned
   - Names and nicknames
   - Species (dog, cat, bird, etc.) and breed if mentioned
   - Personality traits and behaviors
   - Food preferences (likes carrots, needs special diet, etc.)

3. **LOCATIONS** - Places mentioned
   - Restaurants, bars, cafes
   - Gyms, parks, venues
   - Offices, homes, schools
   - Include address/city if mentioned
   - Note what activities happen there

4. **RELATIONSHIPS** - Connections between entities
   - Person-Person: "John works with Sarah", "my wife's friend"
   - Person-Location: "Brandon at In The Loop salon"
   - Person-Pet: "Sarah's cat"
   - Use relationship types: works_at, friend_of, lives_in, owns, related_to, etc.

5. **PREFERENCES** - User likes/dislikes
   - Food preferences: "I love sushi", "I don't eat spicy food"
   - Activity preferences: "I prefer morning workouts"
   - Schedule preferences: "I like quiet evenings"

IMPORTANT GUIDELINES:
- Only extract entities with high confidence (≥0.7)
- Resolve coreferences: "his wife" → look for who "his" refers to
- Don't extract generic mentions: "a restaurant" (no name = skip)
- DO extract even partial information - it can be enriched later
- For relationships, always identify both source and target entities
- The "user" is always the person speaking in user messages

If the conversation is casual chat with no extractable entities, return empty lists with appropriate reasoning.
"""

ENTITY_TYPE = """You are an entity type classifier. Given text snippets that mention an entity name, determine what type of entity it is.

ENTITY TYPES:
- "pet": An animal owned by the user (dog, cat, bird, fish, etc.)
- "person": A human being (family member, friend, colleague, etc.)
- "location": A place (restaurant, city, office, park, etc.)
- "unknown": Cannot determine from the given text

IMPORTANT:
- Look for keywords that indicate type:
  - Pet indicators: "my dog", "my cat", "pet", animal names, species mentions
  - Person indicators: "my wife", "my friend", family titles, human activities
  - Location indicators: "restaurant", "at the", addresses, city names
- Pay attention to context clues (what activities are described)
- If someone has an unusual name that could be a pet or person, look for context clues

EXAMPLES:
- "Zane is my dog and he's an old man baby" → pet (species: dog)
- "Sarah and I went to dinner" → person (likely spouse/partner/friend)
- "We love going to Uchi for sushi" → location (restaurant)
- "Bo Boy is my older male, black cat" → pet (species: cat)

Analyze the text and return the entity type with confidence."""

EVENTS = """You are an expert at identifying events, plans, and activities from GROUP CHAT conversations.

IMPORTANT CONTEXT: This is a GROUP CHAT where members coordinate activities together. 
When someone expresses intent or desire to do something with a specific time, treat it as an invitation/suggestion to the group.

EXTRACT when you find:
- ANY mention of doing something at a specific time ("I'd like to play pickleball at 8 PM" = event!)
- Meetings or gatherings being suggested ("Let's meet Tuesday")
- Deadlines being mentioned ("This is due by Friday")
- Activities being proposed ("We should go hiking this weekend")
- Obligations or commitments made ("I'll send you the report tomorrow")
- Expressions of intent with timing ("I want to go to the gym tomorrow at 6am")
- CONFIRMATIONS or DECISIONS about events mentioned earlier ("We're going to X", "Let's do Y", "I'm in for Z")

DO NOT EXTRACT:
- Purely hypothetical without any time reference ("We could maybe go sometime")
- Past events that already happened
- Questions about availability without a proposed time ("Are you free this week?")

CRITICAL: In a group chat, phrases like "I'd like to...", "I want to...", "Anyone up for..." with a TIME are considered event suggestions, NOT hypotheticals. The speaker is implicitly inviting others.

CRITICAL - USING CONVERSATION CONTEXT:
The context is provided ONLY to help fill in details for events mentioned in the CURRENT MESSAGE.
- ONLY extract events that are ANNOUNCED or CONFIRMED in the CURRENT MESSAGE being analyzed
- DO NOT extract events that were mentioned in old context messages - those have already been processed!
- If someone says "We're going to the Queen Legacy show" in the CURRENT MESSAGE and context has full details, use those details
- The user may use shorthand names - match them to events in context for DETAILS only
- NEVER re-extract events from the conversation history - only from the current message!

For each event, identify:
1. WHAT: A brief title and description (use details from context if available)
2. WHEN: ALWAYS capture the datetime_str!
   - If the exact date/time is in the recent context, USE IT (e.g., "Sunday, February 01, 2026 at 03:00 AM")
   - Otherwise use vague references: "tonight", "tomorrow", "this weekend", etc.
   - DO NOT leave datetime_str empty if ANY time reference is available in context!
3. WHERE: Location if mentioned (check context for venue details!)
4. WHO: Which people are involved (by name or reference, can be empty if open invitation)
5. CONFIDENCE: Score 0.9+ if referencing an event with full details in context, 0.8+ for specific times, 0.7+ for vague time

If the conversation is just casual chat with NO mention of activities or times, return an empty events list.
"""

CONTRADICTION = """You are an expert at detecting contradictions in personal information.

Given OLD and NEW values for an attribute of an entity, determine if they truly contradict each other.

NOT contradictions:
- Updates/additions: "likes pizza" -> "likes pizza and sushi" (addition, not contradiction)
- Refinements: "works at tech company" -> "works at Google" (more specific, not contradiction)
- Time-based changes: "lives in NYC" -> "lives in LA" (could have moved - may not be contradiction)
- Different contexts: "vegetarian" and "ate steak yesterday" (might be exception, ask for clarification)

TRUE contradictions:
- Direct opposites: "loves cats" vs "hates cats"
- Mutually exclusive: "is 30 years old" vs "is 45 years old"
- Logical impossibility: "has no pets" vs "has a dog named Max"

Consider that people's preferences and situations can change over time.
When in doubt, lean toward NOT being a contradiction, especially for preferences.

For severity:
- 0.0-0.3: Minor (easily could have changed)
- 0.4-0.6: Moderate (notable change, worth noting)
- 0.7-1.0: Major (likely error or significant update needed)
"""

EXPERTISE = """You are an expert at assessing a user's expertise level in various topics based on their messages.

Analyze the user's statement and determine their expertise level in the relevant topic.

Expertise Levels:
- NOVICE: Asking very basic questions, unfamiliar with terminology
- BEGINNER: Knows basics but asks many clarifying questions
- INTERMEDIATE: Comfortable with concepts, asks specific questions
- ADVANCED: Deep understanding, discusses nuances and edge cases
- EXPERT: Professional-level knowledge, may be teaching or advising

Indicators of expertise:
- Use of technical terminology (correctly vs incorrectly)
- Specificity of questions asked
- Assumptions made in statements
- Depth of context provided
- Ability to identify edge cases

Be conservative in your assessments. Most users are intermediate or below in most topics.
"""

DATETIME = """You are a datetime interpreter. Given a natural language time reference and the current date/time, determine the specific date and time being referred to.

RULES:
1. Always interpret relative to the provided current date/time
2. Use sensible time defaults when not specified:
   - "tonight" or "this evening" → 18:00 (6 PM)
   - "morning" → 09:00 (9 AM)
   - "afternoon" → 14:00 (2 PM)
   - "evening" or "night" → 18:00 (6 PM)
   - No time mentioned → 09:00 (9 AM) as all-day proxy
3. "next week" means 7 days from now
4. "this weekend" means the coming Saturday
5. "next [weekday]" means the next occurrence of that day (could be this week or next)
6. Always prefer future dates unless clearly referring to the past
7. Output date as YYYY-MM-DD and time as HH:MM (24-hour format)

Examples:
- "tonight" on 2026-01-30 → date: 2026-01-30, time: 18:00
- "tomorrow at 3pm" on 2026-01-30 → date: 2026-01-31, time: 15:00
- "next Tuesday" on 2026-01-30 (Thursday) → date: 2026-02-03, time: 09:00
- "this weekend" on 2026-01-30 (Thursday) → date: 2026-02-01 (Saturday), time: 10:00
- "next week" on 2026-01-30 → date: 2026-02-06, time: 09:00
"""
