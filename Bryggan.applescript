-- WebAgent Dock (internal name: Bryggan, "the bridge"). Versions 4 and 5 below are from
-- before it became public.
--
-- Robust signature-based Safari listener for bridge_runner.py.
--
-- Bryggan is started deliberately, when the user wants a web AI to take over the
-- work. That moment IS the product: everything after the handshake was already
-- solid, but the handover itself used to be a reading list. Version 4 replaced
-- it with a generated picture of where the work actually stands.
--
-- Version 5 makes Bryggan a standalone tool rather than part of one repository.
-- config.json holds a list of targets; picking one is the first question, and
-- it decides the project root, the handshake profile, the brief and often the
-- ChatGPT conversation. The audit trail lives with Bryggan, so no target folder
-- gets littered with a .bridge directory.
--
-- Changes in 4.0:
-- - Asks for mode and scope at startup, then generates a handover brief from
--   the repository state and sends it as part of the handshake.
-- - The handshake body lives in handshake.md, not in string concatenation, so
--   the prompt can be edited without recompiling the app.
-- - The target conversation is read from .bridge/config.json instead of being
--   hardcoded in a property that rots silently between uses.
-- - Text enters the composer via execCommand('insertText'), the same technique
--   ask_llm.py uses. No clipboard hijacking, no Cmd+V, no focus theft.
-- - A sent message is verified to have landed rather than assumed.
-- - One audit directory per job: the runner is handed --session-dir, so the
--   controller and the runner stop writing two parallel trails.
-- - Result compaction moved into the runner (--chat-result-file). The 60-line
--   Python program that used to be assembled here as an AppleScript string
--   literal is gone.
--
-- Safari requirement:
-- Develop > Allow JavaScript from Apple Events
--
-- Automation requirement:
-- The app that starts the script (usually Terminal) must be allowed to control Safari and
-- System Events. Nothing here clicks or types, so Accessibility is not needed.

use scripting additions

property bridgeName : "WebAgent Dock"
property bridgeVersion : "0.2.0"

-- Set from config.json by askTarget(). A hardcoded conversation id is stale the
-- moment a new conversation is started, and it fails at the worst possible time.
property defaultBridgeHome : ""

property fallbackConversationURL : "https://chatgpt.com/"
property targetConversationURL : "https://chatgpt.com/"
property preferredProjectURLFragment : ""
property preferredConversationFragment : ""

property pollDelaySeconds : 0.25
property stablePollsRequired : 4
property heartbeatEveryPolls : 120
property composerTimeoutSeconds : 180
property maxChatResultCharacters : 24000
property bridgeRetentionDays : 21
property sendAttempts : 3
property debugLogging : false
property logTerminalWindowId : 0

-- Provider selectors, filled from config.json by loadProvider(). Defaults are
-- ChatGPT's, so a missing provider entry degrades to what was already verified
-- rather than to nothing. Lifted from the Council project.
property providerId : "chatgpt"
property providerLabel : "ChatGPT"
property providerDomain : "chatgpt.com"
property providerInputSelectors : "div#prompt-textarea,#prompt-textarea,[contenteditable=\"true\"]"
property providerSendSelectors : "[data-testid=\"send-button\"],button[aria-label*=\"Skicka\"],button[aria-label*=\"Send\"]"
property providerAssistantSelectors : "[data-message-author-role=\"assistant\"]"
property providerMessageIdAttribute : "data-message-id"
property providerStopSelectors : "button[data-testid=\"stop-button\"],.streaming-animation"
property providerSendMode : "button"
property providerVerified : true

property blockPrefix : "BRIDGE:"
property blockEndMarker : ":END:"

on run
	try
		my runBridge()
	on error errorMessage number errorNumber
		display alert bridgeName message ¬
			("Fel " & errorNumber & ":" & linefeed & errorMessage) as critical
	end try
end run

on runBridge()
	set scriptPath to my getScriptPath()
	set scriptPath to my removeTrailingSlash(scriptPath)
	
	if scriptPath is "" then
		error "Could not determine the WebAgent Dock folder. Save the AppleScript first."
	end if
	
	set bridgeHome to my parentDirectory(scriptPath)
	
	if not my fileExists(bridgeHome & "/bridge_runner.py") then
		if my fileExists(defaultBridgeHome & "/bridge_runner.py") then
			set bridgeHome to defaultBridgeHome
		end if
	end if
	
	set runnerPath to bridgeHome & "/bridge_runner.py"
	set configReaderPath to bridgeHome & "/bryggan_config.py"
	
	if not my fileExists(runnerPath) then
		error "bridge_runner.py saknas bredvid Bryggan: " & runnerPath
	end if
	
	if not my fileExists(configReaderPath) then
		error "bryggan_config.py saknas bredvid Bryggan: " & configReaderPath
	end if
	
	my verifyRunner(runnerPath)
	
	my loadProvider(configReaderPath)
	
	set restored to my loadTargetState(bridgeHome)
	set targetId to item 1 of restored
	set projectRoot to item 2 of restored
	set handshakePath to item 3 of restored
	set targetLabel to item 4 of restored
	
	my pruneOldSessions(runnerPath, bridgeHome)
	
	my openLogTerminal(bridgeHome)
	my logStatus(bridgeHome, "START | Bryggan " & bridgeVersion)
	my logStatus(bridgeHome, "RUNNER | Self-test OK | " & runnerPath)
	my logStatus(bridgeHome, "HOME | " & bridgeHome)
	my logStatus(bridgeHome, "PROVIDER | " & providerId & " (" & providerLabel & ¬
		") | verified=" & providerVerified & " | " & providerDomain)
	
	if not providerVerified then
		my logStatus(bridgeHome, ¬
			"PROVIDER | VARNING: " & providerId & " har aldrig provkorts skarpt. " & ¬
			"Selektorerna kommer fran Council men ar otestade i Bryggan.")
	end if
	
	-- The conversation target comes from loadProvider(), which already falls back
	-- to the shared "chat" section inside bryggan_config.py. Reading "chat" again
	-- here used to OVERWRITE the provider's own conversation_url and fragments a
	-- few lines after loadProvider had set them. Invisible today because both are
	-- https://chatgpt.com/ with empty fragments, but it silently discarded any
	-- per-provider pinned conversation, which the config explicitly supports.
	
	set targetInfo to my findChatGPTTab(bridgeHome)
	set targetWindowId to item 1 of targetInfo
	set targetTabIndex to item 2 of targetInfo
	set targetURL to item 3 of targetInfo
	
	my waitForPromptBox(targetWindowId, targetTabIndex)
	my logStatus(bridgeHome, "CHAT | Connected to " & targetURL & " (window ID: " & targetWindowId & ", tab: " & targetTabIndex & ")")
	
	set lastHandledSignature to my latestBridgeBlockSignature(targetWindowId, targetTabIndex)
	
	set handshakeText to my buildBootstrap(bridgeHome, configReaderPath, runnerPath, targetURL, targetLabel, targetId)
	
	my sendChatMessage(targetWindowId, ¬
		targetTabIndex, ¬
		handshakeText)
	
	set lastHandledSignature to my latestBridgeBlockSignature(targetWindowId, targetTabIndex)
	
	my logStatus(bridgeHome, ¬
		"HANDSHAKE | Sent; validated signature listener active")
	
	display notification ¬
		"Ansluten. Terminalen visar status." with title ¬
		(bridgeName & " " & bridgeVersion)
	
	set jobNumber to 0
	set pollNumber to 0
	
	set candidateSignature to ""
	set candidateRequestJSON to ""
	set candidateRawBlock to ""
	set candidateStableCount to 0
	
	set lastInvalidProbeKey to ""
	-- Declared here, with the loop's other locals. It was previously only ever
	-- assigned INSIDE the loop, so the first job raised "Variabeln
	-- lastBlockWasRejected ar inte definierad" (-2753) and the listener stopped
	-- processing while still logging heartbeats - alive-looking and useless.
	-- AppleScript catches this at runtime, not at compile time, which is why
	-- osacompile stayed green.
	set lastBlockWasRejected to false
	set shutdownRequested to false
	
	repeat
		try
			if not my targetStillExists(targetWindowId, targetTabIndex, bridgeHome) then
				
				my logStatus(bridgeHome, ¬
					"CHAT | Tab disappeared; searching again")
				
				set targetInfo to my waitForChatGPTTab(bridgeHome)
				set targetWindowId to item 1 of targetInfo
				set targetTabIndex to item 2 of targetInfo
				set targetURL to item 3 of targetInfo
				
				set lastHandledSignature to my latestBridgeBlockSignature(targetWindowId, targetTabIndex)
				
				set candidateSignature to ""
				set candidateRequestJSON to ""
				set candidateRawBlock to ""
				set candidateStableCount to 0
				
				my logStatus(bridgeHome, ¬
					"CHAT | Reattached to " & targetURL & " (window ID: " & targetWindowId & ", tab: " & targetTabIndex & ")")
			end if
			
			set probeResult to my latestBridgeJobProbe(targetWindowId, targetTabIndex)
			
			set blockSignature to item 1 of probeResult
			set requestJSON to item 2 of probeResult
			set rawBlock to item 3 of probeResult
			set isGenerating to item 4 of probeResult
			set probeError to item 5 of probeResult
			
			if probeError is not "" then
				set invalidKey to probeError & ":" & ((length of rawBlock) as text)
				
				if invalidKey is not lastInvalidProbeKey then
					set lastInvalidProbeKey to invalidKey
					
					set invalidArchive to my archiveInvalidProbe(bridgeHome, rawBlock, probeError)
					
					my logStatus(bridgeHome, ¬
						"PROBE_INVALID_JSON | " & probeError & ¬
						" | archived=" & invalidArchive)
					
					-- Tell the model. Archiving and logging in silence is a hang
					-- it cannot diagnose: it waits for a result to a request it
					-- does not know was malformed.
					set lastBlockWasRejected to true
					
					my sendChatMessage(¬
						targetWindowId, ¬
						targetTabIndex, ¬
						"BRIDGE_RESULT:" & linefeed & ¬
						my rejectedBlockJSON(probeError, ¬
							my bridgeStateField(jobNumber, targetId, ¬
								my protocolReminderText(jobNumber, true))))
					
					set lastHandledSignature to ¬
						my latestBridgeBlockSignature(¬
							targetWindowId, targetTabIndex)
				end if
				
				set candidateSignature to ""
				set candidateRequestJSON to ""
				set candidateRawBlock to ""
				set candidateStableCount to 0
				
			else
				set lastInvalidProbeKey to ""
				
				if blockSignature is not "" and ¬
					blockSignature is not lastHandledSignature then
					
					if blockSignature is candidateSignature then
						set candidateStableCount to candidateStableCount + 1
					else
						set candidateSignature to blockSignature
						set candidateRequestJSON to requestJSON
						set candidateRawBlock to rawBlock
						set candidateStableCount to 1
						
						my logStatus(bridgeHome, ¬
							"DETECTED | Valid BRIDGE block candidate")
					end if
					
					if isGenerating is false and ¬
						candidateStableCount is greater than or equal to ¬
						stablePollsRequired then
						
						set lastHandledSignature to candidateSignature
						set jobNumber to jobNumber + 1
						
						my logStatus(bridgeHome, ¬
							"JOB " & jobNumber & ¬
							" | Stable validated BRIDGE block")
						
						set requestedAction to my jsonFieldValue(candidateRequestJSON, "action")
						
						if requestedAction is "shutdown" then
							my logStatus(bridgeHome, "SHUTDOWN | Begard av modellen")
							
							set chatResultJSON to my handleShutdown(¬
								candidateRequestJSON, ¬
								my bridgeStateField(jobNumber, targetId, ""))
							
							set shutdownRequested to true
							
						else if requestedAction is "set_target" then
							set switchResult to my handleSetTarget(candidateRequestJSON, ¬
								configReaderPath, ¬
								bridgeHome)
							
							set targetId to item 1 of switchResult
							set projectRoot to item 2 of switchResult
							set handshakePath to item 3 of switchResult
							set targetLabel to item 4 of switchResult
							set chatResultJSON to item 5 of switchResult
							
							my logStatus(bridgeHome, ¬
								"TARGET | " & targetId & " | " & projectRoot)
							
						else if projectRoot is "" then
							set chatResultJSON to my noTargetJSON(configReaderPath)
							
							my logStatus(bridgeHome, ¬
								"REFUSED | " & requestedAction & " before any target chosen")
							
						else
							set executionResult to my executeRequest(candidateRequestJSON, ¬
								candidateRawBlock, ¬
								runnerPath, ¬
								projectRoot, ¬
								bridgeHome, ¬
								jobNumber)
							
							set resultJSON to item 1 of executionResult
							set chatResultPath to item 4 of executionResult
							
							set chatResultJSON to my prepareResultForChat(resultJSON, ¬
								chatResultPath)
						end if
						
						set chatResultJSON to my injectBridgeState(¬
							chatResultJSON, ¬
							my bridgeStateField(jobNumber, targetId, ¬
								my protocolReminderText(jobNumber, lastBlockWasRejected)))
						
						set lastBlockWasRejected to false
						
						my logStatus(bridgeHome, ¬
							"JOB " & jobNumber & ¬
							" | Sending BRIDGE_RESULT")
						
						my sendChatMessage(targetWindowId, ¬
							targetTabIndex, ¬
							"BRIDGE_RESULT:" & linefeed & chatResultJSON)
						
						set lastHandledSignature to my latestBridgeBlockSignature(targetWindowId, targetTabIndex)
						
						if shutdownRequested then exit repeat
						
						set candidateSignature to ""
						set candidateRequestJSON to ""
						set candidateRawBlock to ""
						set candidateStableCount to 0
					end if
					
				else
					set candidateSignature to ""
					set candidateRequestJSON to ""
					set candidateRawBlock to ""
					set candidateStableCount to 0
				end if
			end if
			
			set pollNumber to pollNumber + 1
			
			if (pollNumber mod heartbeatEveryPolls) is 0 then
				my logStatus(bridgeHome, ¬
					"HEARTBEAT | Listener active | jobs=" & jobNumber)
			end if
			
		on error loopError number loopErrorNumber
			my logStatus(bridgeHome, ¬
				"LOOP_ERROR " & loopErrorNumber & " | " & loopError)
			
			delay 1
		end try
		
		if shutdownRequested then exit repeat
		
		delay pollDelaySeconds
	end repeat
	
	my logStatus(bridgeHome, "SHUTDOWN | Stanger loggfonstret och avslutar")
	my stopStrayTails(bridgeHome)
	my closeLogTerminal()
	
	display notification "Bryggan avslutad." with title bridgeName
end runBridge

-- MARK: - Shutdown

on handleShutdown(requestJSON, bridgeState)
	-- A controller action, like set_target: it ends the session rather than
	-- doing work in a project, so the runner is the wrong place for it.
	--
	-- The confirmation is sent BEFORE anything is torn down. Quitting first
	-- would leave the model waiting for a result that can no longer arrive,
	-- which is the same silent hang that BlockRejected exists to prevent.
	set requestId to my jsonFieldValue(requestJSON, "id")
	if requestId is "" then set requestId to "shutdown"
	
	set reasonText to my jsonFieldValue(requestJSON, "reason")
	
	return "{" & ¬
		"\"schema_version\":1," & ¬
		"\"id\":\"" & my jsonEscape(requestId) & "\"," & ¬
		"\"action\":\"shutdown\"," & ¬
		"\"status\":\"ok\"," & ¬
		"\"ok\":true," & ¬
		"\"data\":{" & ¬
		"\"message\":\"Bryggan stanger nu. Loggfonstret stangs och lyssnaren avslutas. " & ¬
		"Safari-fliken lamnas orord, sa konversationen finns kvar. " & ¬
		"Starta om med Starta Bryggan.command nar du vill fortsatta.\"," & ¬
		"\"reason\":\"" & my jsonEscape(reasonText) & "\"" & ¬
		"}," & ¬
		"\"error\":null," & ¬
		bridgeState & ¬
		"}"
end handleShutdown

-- MARK: - Talking back to the model

on rejectedBlockJSON(probeError, bridgeState)
	-- A rejected block used to be archived, logged, and NOT mentioned to the
	-- model. From its side that is a silent hang: it waits for a result to a
	-- request it does not know was malformed. Same failure class that was fixed
	-- on the send path and left on the receive path - and it bites hardest in a
	-- long session, because drift makes bad blocks likelier exactly as the
	-- conversation grows.
	return "{" & ¬
		"\"schema_version\":1," & ¬
		"\"id\":null," & ¬
		"\"action\":null," & ¬
		"\"status\":\"error\"," & ¬
		"\"ok\":false," & ¬
		"\"data\":null," & ¬
		"\"error\":{" & ¬
		"\"type\":\"BlockRejected\"," & ¬
		"\"message\":\"" & my jsonEscape(probeError) & "\"," & ¬
		"\"fix\":\"Blocket kunde inte tolkas och kordes INTE. Skicka om det: " & ¬
		"exakt en fenced kodruta, forsta raden BRIDGE:, sista raden :END:, och " & ¬
		"giltig JSON emellan. Ingen text utanfor kodrutan.\"" & ¬
		"}," & ¬
		bridgeState & ¬
		"}"
end rejectedBlockJSON

on bridgeStateField(jobNumber, targetId, noteText)
	-- Rides along on the envelope that already goes back every round, instead of
	-- costing a whole extra turn as a periodic reminder would. Roughly 40 tokens
	-- against a median result of ~417, and because it sits INSIDE the JSON it
	-- reads as metadata rather than as a message to answer.
	set stateText to "\"_bridge\":{" & ¬
		"\"job\":" & jobNumber & "," & ¬
		"\"target\":\"" & my jsonEscape(targetId) & "\""

	if noteText is not "" then
		set stateText to stateText & ",\"note\":\"" & my jsonEscape(noteText) & "\""
	end if

	return stateText & "}"
end bridgeStateField

on protocolReminderText(jobNumber, lastWasRejected)
	-- Adaptive: normally silent, a real correction right after a rejection, and
	-- a light nudge every tenth job to counter drift over a long session.
	if lastWasRejected then
		return "Forra blocket forkastades. Ett jobb per svar, exakt en fenced " & ¬
			"kodruta, BRIDGE: forst och :END: sist, giltig JSON emellan."
	end if

	if jobNumber > 0 and (jobNumber mod 10) is 0 then
		return "Paminnelse: ett jobb per svar, exakt en fenced kodruta med " & ¬
			"BRIDGE: och :END:, ingen text utanfor. Stora resultat ligger " & ¬
			"komplett pa disk - las dem med read_file istallet for att be om " & ¬
			"dem igen."
	end if

	return ""
end protocolReminderText

on injectBridgeState(resultJSON, stateField)
	-- Splice the state field in before the closing brace. Done textually rather
	-- than by re-serialising, because the runner's compact JSON is exactly what
	-- has to reach the model unchanged.
	set trimmed to resultJSON

	repeat while trimmed ends with linefeed or trimmed ends with return or ¬
		trimmed ends with space or trimmed ends with tab
		set trimmed to text 1 thru -2 of trimmed
	end repeat

	if trimmed does not end with "}" then return resultJSON

	return (text 1 thru -2 of trimmed) & "," & stateField & "}"
end injectBridgeState

-- MARK: - Provider selection

on loadProvider(configReaderPath)
	-- Which chat service to drive. Selectors come from config.json (originally
	-- lifted from the Council project), so adding a service is an edit there
	-- rather than a code change.
	set detail to my readConfig(configReaderPath, {"provider"})
	set fieldItems to my splitText(detail, "|~|")

	if (count of fieldItems) is less than 14 then
		error "Could not read the provider definition from config.json."
	end if

	set providerId to item 1 of fieldItems
	set providerLabel to item 2 of fieldItems
	set providerDomain to item 3 of fieldItems
	set targetConversationURL to item 4 of fieldItems
	set preferredProjectURLFragment to item 5 of fieldItems
	set preferredConversationFragment to item 6 of fieldItems
	set providerInputSelectors to item 7 of fieldItems
	set providerSendSelectors to item 8 of fieldItems
	set providerAssistantSelectors to item 9 of fieldItems
	set providerMessageIdAttribute to item 10 of fieldItems
	set providerStopSelectors to item 11 of fieldItems
	set providerSendMode to item 12 of fieldItems
	set providerVerified to (item 14 of fieldItems is "1")

	try
		set stablePollsRequired to (item 13 of fieldItems) as integer
	end try

	if providerInputSelectors is "" then
		error "Providern " & providerId & " saknar inmatningsselektor i config.json."
	end if

	if providerDomain is "" then
		error "Providern " & providerId & " saknar domain i config.json."
	end if
end loadProvider

on selectorArrayJS(selectorGroup)
	-- Turn "a,b,c" into a JS array literal, split on commas that are not inside
	-- brackets or quotes - ':not(.x, .y)' and '[a="b,c"]' must survive intact.
	set pythonCode to "import sys, json" & linefeed & ¬
		"s=sys.argv[1]; out=[]; buf=''; depth=0; q=''" & linefeed & ¬
		"for ch in s:" & linefeed & ¬
		"    if q:" & linefeed & ¬
		"        buf+=ch" & linefeed & ¬
		"        if ch==q: q=''" & linefeed & ¬
		"        continue" & linefeed & ¬
		"    if ch in '\"\\'': q=ch; buf+=ch; continue" & linefeed & ¬
		"    if ch in '([': depth+=1" & linefeed & ¬
		"    elif ch in ')]': depth-=1" & linefeed & ¬
		"    if ch==',' and depth<=0:" & linefeed & ¬
		"        out.append(buf.strip()); buf=''" & linefeed & ¬
		"    else: buf+=ch" & linefeed & ¬
		"out.append(buf.strip())" & linefeed & ¬
		"print(json.dumps([x for x in out if x]), end='')"

	try
		return do shell script ¬
			"/usr/bin/python3 -c " & quoted form of pythonCode & ¬
			" " & quoted form of selectorGroup
	on error
		return "[]"
	end try
end selectorArrayJS

-- MARK: - Config access

on readConfig(configReaderPath, argumentList)
	set commandText to "/usr/bin/python3 " & quoted form of configReaderPath
	
	repeat with argumentValue in argumentList
		set commandText to commandText & " " & quoted form of (argumentValue as text)
	end repeat
	
	try
		set replyText to do shell script commandText
	on error errorMessage number errorNumber
		error "config.json could not be read (" & errorNumber & "): " & errorMessage
	end try
	
	-- The reader exits 3 and prints CONFIG_ERROR when the JSON will not parse.
	-- A hand edit that drops a comma used to yield an empty target list and a
	-- bootstrap prompt with no menu - the bridge looked fine and had nothing to
	-- offer. Verified on a real edit 2026-07-27.
	if replyText starts with "CONFIG_ERROR" then
		set errorItems to my splitText(replyText, "|~|")
		
		if (count of errorItems) is greater than or equal to 2 then
			error "config.json: " & item 2 of errorItems
		end if
		
		error "config.json kunde inte tolkas."
	end if
	
	return replyText
end readConfig

on generateBrief(configReaderPath, targetId, projectRoot, handoverMode, handoverScope)
	try
		set briefSpec to my readConfig(configReaderPath, ¬
			{"brief", targetId, "--root", projectRoot})
	on error
		return "(No status brief configured for " & targetId & ".)"
	end try
	
	if briefSpec is "" then
		return "(No status brief configured for " & targetId & ".)"
	end if
	
	set briefArguments to my splitText(briefSpec, "|~~|")
	set commandText to ""
	
	repeat with argumentValue in briefArguments
		set commandText to commandText & quoted form of (argumentValue as text) & " "
	end repeat
	
	if handoverMode is not "" then
		set commandText to commandText & "--mode " & quoted form of handoverMode & " "
	end if
	
	if handoverScope is not "" then
		set commandText to commandText & "--scope " & quoted form of handoverScope
	end if
	
	try
		return do shell script commandText
	on error errorMessage number errorNumber
		return "(The status brief could not be generated: " & errorMessage & ")"
	end try
end generateBrief

-- MARK: - Target switching (controller actions)

on jsonFieldValue(jsonText, fieldName)
	set pythonCode to "import json,sys" & linefeed & ¬
		"try:" & linefeed & ¬
		"    d=json.loads(sys.argv[1])" & linefeed & ¬
		"    v=d.get(sys.argv[2])" & linefeed & ¬
		"except Exception:" & linefeed & ¬
		"    v=None" & linefeed & ¬
		"print('' if v is None else str(v), end='')"
	
	try
		return do shell script ¬
			"/usr/bin/python3 -c " & quoted form of pythonCode & ¬
			" " & quoted form of jsonText & ¬
			" " & quoted form of fieldName
	on error
		return ""
	end try
end jsonFieldValue

on handleSetTarget(requestJSON, configReaderPath, bridgeHome)
	set requestId to my jsonFieldValue(requestJSON, "id")
	if requestId is "" then set requestId to "set_target"
	
	set wantedId to my jsonFieldValue(requestJSON, "target")
	set wantedRoot to my jsonFieldValue(requestJSON, "root")
	set wantedMode to my jsonFieldValue(requestJSON, "mode")
	set wantedScope to my jsonFieldValue(requestJSON, "scope")
	
	if wantedId is "" then
		return {"", "", "", "", my controlErrorJSON(requestId, ¬
			"Workspace id is missing. Choose an item from the workspace list.", my targetMenuText(configReaderPath))}
	end if
	
	set detail to ""
	
	try
		set detail to my readConfig(configReaderPath, {"target", wantedId})
	end try
	
	if detail is "" then
		return {"", "", "", "", my controlErrorJSON(requestId, ¬
			"unknown target: " & wantedId, my targetMenuText(configReaderPath))}
	end if
	
	set detailItems to my splitText(detail, "|~|")
	
	if (count of detailItems) is less than 9 then
		return {"", "", "", "", my controlErrorJSON(requestId, ¬
			"incomplete target definition for " & wantedId, "")}
	end if
	
	set chosenLabel to item 2 of detailItems
	set chosenRoot to item 3 of detailItems
	set chosenHandshake to item 4 of detailItems
	set modesText to item 5 of detailItems
	set askRoot to (item 6 of detailItems is "1")
	
	if wantedRoot is not "" then set chosenRoot to wantedRoot
	
	if askRoot and wantedRoot is "" then
		return {"", "", "", "", my controlErrorJSON(requestId, ¬
			"this mode needs a folder. Ask the user which one, and resend " & ¬
			"with \"root\":\"/absolute/path\".", "")}
	end if
	
	set verdict to my readConfig(configReaderPath, {"check-root", chosenRoot})
	
	if verdict does not start with "OK" then
		return {"", "", "", "", my controlErrorJSON(requestId, verdict, "")}
	end if
	
	set targetConversationURL to item 7 of detailItems
	set preferredProjectURLFragment to item 8 of detailItems
	set preferredConversationFragment to item 9 of detailItems
	
	if modesText is not "" and wantedMode is "" then
		set wantedMode to item 1 of my splitText(modesText, ",")
	end if
	
	set briefText to my generateBrief(configReaderPath, wantedId, ¬
		chosenRoot, wantedMode, wantedScope)
	
	set profileText to ""
	
	if my fileExists(chosenHandshake) then
		set profileText to my readUTF8File(chosenHandshake)
		set profileText to my replaceText("{{PROTOCOL}}", "", profileText)
		set profileText to my replaceText("{{BRIEF}}", briefText, profileText)
		set profileText to my replaceText("{{BRIDGE_HOME}}", bridgeHome, profileText)
		set profileText to my replaceText("{{RUNNER_PATH}}", ¬
			bridgeHome & "/bridge_runner.py", profileText)
		set profileText to my replaceText("{{PROJECT_ROOT}}", chosenRoot, profileText)
		set profileText to my replaceText("{{TARGET_URL}}", targetConversationURL, profileText)
		set profileText to my replaceText("{{VERSION}}", bridgeVersion, profileText)
	else
		set profileText to briefText
	end if
	
	set resultJSON to "{" & ¬
		"\"schema_version\":1," & ¬
		"\"id\":\"" & my jsonEscape(requestId) & "\"," & ¬
		"\"action\":\"set_target\"," & ¬
		"\"status\":\"ok\"," & ¬
		"\"ok\":true," & ¬
		"\"data\":{" & ¬
		"\"target\":\"" & my jsonEscape(wantedId) & "\"," & ¬
		"\"label\":\"" & my jsonEscape(chosenLabel) & "\"," & ¬
		"\"project_root\":\"" & my jsonEscape(chosenRoot) & "\"," & ¬
		"\"mode\":\"" & my jsonEscape(wantedMode) & "\"," & ¬
		"\"briefing\":\"" & my jsonEscape(profileText) & "\"" & ¬
		"}," & ¬
		"\"error\":null" & ¬
		"}"
	
	my saveTargetState(bridgeHome, wantedId, chosenRoot, chosenHandshake, chosenLabel)
	
	return {wantedId, chosenRoot, chosenHandshake, chosenLabel, resultJSON}
end handleSetTarget

on saveTargetState(bridgeHome, targetId, projectRoot, handshakePath, targetLabel)
	set statePath to bridgeHome & "/.bridge/state.json"
	
	set stateJSON to "{" & ¬
		"\"target\":\"" & my jsonEscape(targetId) & "\"," & ¬
		"\"root\":\"" & my jsonEscape(projectRoot) & "\"," & ¬
		"\"handshake\":\"" & my jsonEscape(handshakePath) & "\"," & ¬
		"\"label\":\"" & my jsonEscape(targetLabel) & "\"" & ¬
		"}"
	
	try
		do shell script "/bin/mkdir -p " & ¬
			quoted form of (bridgeHome & "/.bridge")
		
		my writeUTF8FileAtomic(statePath, stateJSON & linefeed)
	end try
end saveTargetState

on loadTargetState(bridgeHome)
	set statePath to bridgeHome & "/.bridge/state.json"
	
	if not my fileExists(statePath) then return {"", "", "", ""}
	
	set readerCode to "import json,sys" & linefeed & ¬
		"try:" & linefeed & ¬
		"    d=json.load(open(sys.argv[1],encoding='utf-8'))" & linefeed & ¬
		"except Exception:" & linefeed & ¬
		"    d={}" & linefeed & ¬
		"import os" & linefeed & ¬
		"root=str(d.get('root') or '')" & linefeed & ¬
		"if not os.path.isdir(root): d={}" & linefeed & ¬
		"print('|~|'.join([str(d.get('target') or ''),str(d.get('root') or '')," & ¬
		"str(d.get('handshake') or ''),str(d.get('label') or '')]), end='')"
	
	try
		set stateText to do shell script ¬
			"/usr/bin/python3 -c " & quoted form of readerCode & ¬
			" " & quoted form of statePath
		
		set stateItems to my splitText(stateText, "|~|")
		
		if (count of stateItems) is greater than or equal to 4 then
			return stateItems
		end if
	end try
	
	return {"", "", "", ""}
end loadTargetState

on targetMenuText(configReaderPath)
	try
		set listing to my readConfig(configReaderPath, {"list-targets"})
	on error
		return ""
	end try
	
	set menuText to ""
	set counter to 0
	
	repeat with recordText in my splitText(listing, "|~~|")
		set fieldItems to my splitText(recordText as text, "|~|")
		
		if (count of fieldItems) is greater than or equal to 2 then
			set counter to counter + 1
			set menuText to menuText & counter & ". " & ¬
				(item 2 of fieldItems) & "  [" & (item 1 of fieldItems) & "]" & linefeed
		end if
	end repeat
	
	return menuText
end targetMenuText

on noTargetJSON(configReaderPath)
	return my controlErrorJSON("no-target", ¬
		"No workspace is selected yet, so no file operations are allowed. " & ¬
		"Ask the user which workspace to use and run set_target first.", my targetMenuText(configReaderPath))
end noTargetJSON

on controlErrorJSON(requestId, messageText, menuText)
	return "{" & ¬
		"\"schema_version\":1," & ¬
		"\"id\":\"" & my jsonEscape(requestId) & "\"," & ¬
		"\"action\":\"set_target\"," & ¬
		"\"status\":\"error\"," & ¬
		"\"ok\":false," & ¬
		"\"data\":null," & ¬
		"\"error\":{" & ¬
		"\"type\":\"TargetError\"," & ¬
		"\"message\":\"" & my jsonEscape(messageText) & "\"," & ¬
		"\"available_targets\":\"" & my jsonEscape(menuText) & "\"" & ¬
		"}" & ¬
		"}"
end controlErrorJSON

on buildBootstrap(bridgeHome, configReaderPath, runnerPath, targetURL, restoredLabel, restoredId)
	set templatePath to bridgeHome & "/profiles/_bootstrap.md"
	
	if my fileExists(templatePath) then
		set templateText to my readUTF8File(templatePath)
	else
		set templateText to "WEBAGENT DOCK IS CONNECTED" & linefeed & linefeed & ¬
			"Ask the user which workspace to use, then send:" & linefeed & ¬
			"BRIDGE:" & linefeed & ¬
			"{\"schema_version\":1,\"id\":\"choose\",\"action\":\"set_target\",\"target\":\"<id>\"}" & linefeed & ¬
			":END:" & linefeed & linefeed & "{{TARGETS}}"
	end if
	
	set protocolPath to bridgeHome & "/profiles/_protocol.md"
	set protocolText to ""
	
	if my fileExists(protocolPath) then
		set protocolText to my readUTF8File(protocolPath)
	end if
	
	set resumeText to ""
	
	if restoredId is not "" then
		set resumeText to "The last selected workspace was **" & restoredLabel & ¬
			"** [" & restoredId & "] and it is still active." & linefeed & ¬
			"Ask the user whether to continue there or switch to another." & ¬
			linefeed
	end if
	
	set templateText to my replaceText("{{RESUME}}", resumeText, templateText)
	set templateText to my replaceText("{{TARGETS}}", my targetMenuText(configReaderPath), templateText)
	set templateText to my replaceText("{{PROTOCOL}}", protocolText, templateText)
	set templateText to my replaceText("{{BRIDGE_HOME}}", bridgeHome, templateText)
	set templateText to my replaceText("{{RUNNER_PATH}}", runnerPath, templateText)
	set templateText to my replaceText("{{TARGET_URL}}", targetURL, templateText)
	set templateText to my replaceText("{{VERSION}}", bridgeVersion, templateText)
	
	return templateText
end buildBootstrap

-- MARK: - Retention

on pruneOldSessions(runnerPath, bridgeHome)
	try
		do shell script ¬
			"/usr/bin/python3 " & quoted form of runnerPath & ¬
			" --audit-root " & quoted form of bridgeHome & ¬
			" --prune-days " & bridgeRetentionDays
	end try
end pruneOldSessions

-- MARK: - Validated Safari probe

on latestBridgeJobProbe(targetWindowId, targetTabIndex)
	-- Provider-generic. Two things differ between services:
	--
	-- 1. The assistant-message container. ChatGPT has
	--    [data-message-author-role="assistant"], Claude .font-claude-response,
	--    Qwen .qwen-chat-message-assistant, and so on. The selectors come from
	--    config.json and are tried in order until one matches.
	-- 2. A stable message id for the dedupe signature. ChatGPT exposes
	--    data-message-id; most others expose nothing, so the signature falls back
	--    to the turn INDEX plus the content hash. That is weaker - virtualising a
	--    long conversation can shift indices - but the hash still distinguishes
	--    different requests, and the controller re-marks the visible block after
	--    every send.
	--
	-- The block is preferably a fenced code block, but a plain-text message is
	-- accepted as a fallback. Verified live 2026-07-27: Gemini emitted a
	-- perfectly correct set_target block as PLAIN TEXT rather than in a code
	-- block, and a probe that only looked inside pre>code was blind to it - the
	-- controller sat waiting while the model waited back. Whether the model
	-- fences the block is the model's choice, and whether the renderer produces
	-- pre>code is the service's; neither is a safety property. The real gate is
	-- both markers plus valid JSON, and that is applied either way.
	--
	-- What does NOT vary is the requirement that both markers be present. A service that reformats fenced code
	-- cannot be driven at all, which is why every provider except ChatGPT is
	-- flagged verified:false until it has actually been round-tripped.
	try
		set javascriptText to ¬
			"(() => {" & ¬
			" const toB64=s=>{" & ¬
			"  const bytes=new TextEncoder().encode(s);" & ¬
			"  let bin='';" & ¬
			"  for(let i=0;i<bytes.length;i+=8192){" & ¬
			"   bin+=String.fromCharCode(...bytes.subarray(i,i+8192));" & ¬
			"  }" & ¬
			"  return btoa(bin);" & ¬
			" };" & ¬
			" const vis=e=>{" & ¬
			"  if(!e)return false;" & ¬
			"  const s=getComputedStyle(e);" & ¬
			"  const r=e.getBoundingClientRect();" & ¬
			"  return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;" & ¬
			" };" & ¬
			" let turns=[];" & ¬
			" for(const s of " & my selectorArrayJS(providerAssistantSelectors) & "){" & ¬
			"  turns=[...document.querySelectorAll(s)];" & ¬
			"  if(turns.length)break;" & ¬
			" }" & ¬
			" if(!turns.length)return '';" & ¬
			" const msg=turns[turns.length-1];" & ¬
			" const blocks=[...msg.querySelectorAll('pre code')];" & ¬
			" let blockIndex=-1;" & ¬
			" let text='';" & ¬
			" for(let i=blocks.length-1;i>=0;i--){" & ¬
			"  const candidate=(blocks[i].innerText||blocks[i].textContent||'').trim();" & ¬
			"  if(candidate.indexOf('BRIDGE:')>=0&&candidate.indexOf(':END:')>=0){" & ¬
			"   blockIndex=i;" & ¬
			"   text=candidate;" & ¬
			"   break;" & ¬
			"  }" & ¬
			" }" & ¬
			" if(blockIndex<0){" & ¬
			"  const whole=(msg.innerText||msg.textContent||'').trim();" & ¬
			"  if(whole.indexOf('BRIDGE:')<0||whole.indexOf(':END:')<0)return '';" & ¬
			"  blockIndex=99;" & ¬
			"  text=whole;" & ¬
			" }" & ¬
			" const from=text.indexOf('BRIDGE:');" & ¬
			" const to=text.lastIndexOf(':END:');" & ¬
			" if(from<0||to<0||to<=from)return '';" & ¬
			" const jsonText=text.slice(from+'BRIDGE:'.length,to).trim();" & ¬
			" let parsed;" & ¬
			" try{" & ¬
			"  parsed=JSON.parse(jsonText);" & ¬
			" }catch(e){" & ¬
			"  return 'INVALID|0|'+toB64(String(e&&e.message?e.message:e))+'|'+toB64(text);" & ¬
			" }" & ¬
			" if(!parsed||typeof parsed!=='object'||Array.isArray(parsed)){" & ¬
			"  return 'INVALID|0|'+toB64('Top-level JSON value must be an object')+'|'+toB64(text);" & ¬
			" }" & ¬
			" const canonical=JSON.stringify(parsed);" & ¬
			" let hash=2166136261;" & ¬
			" for(let i=0;i<canonical.length;i++){" & ¬
			"  hash^=canonical.charCodeAt(i);" & ¬
			"  hash=Math.imul(hash,16777619);" & ¬
			" }" & ¬
			" const idAttr=" & my javascriptStringLiteral(providerMessageIdAttribute) & ";" & ¬
			" let messageId='';" & ¬
			" if(idAttr){" & ¬
			"  const holder=msg.closest('['+idAttr+']')||msg;" & ¬
			"  messageId=holder.getAttribute(idAttr)||'';" & ¬
			" }" & ¬
			" if(!messageId)messageId='t'+(turns.length-1);" & ¬
			" const signature=messageId+':'+blockIndex+':'+canonical.length+':'+(hash>>>0).toString(16);" & ¬
			" const stopSel=" & my selectorArrayJS(providerStopSelectors) & ";" & ¬
			" let generating=false;" & ¬
			" if(stopSel.length){" & ¬
			"  generating=[...document.querySelectorAll(stopSel.join(','))].some(vis);" & ¬
			" }" & ¬
			" return encodeURIComponent(signature)+'|'+(generating?'1':'0')+'|'+toB64(canonical)+'|'+toB64(text);" & ¬
			"})()"
		
		set probeText to my runJavaScript(targetWindowId, targetTabIndex, javascriptText)
		
		if probeText is "" then
			return {"", "", "", false, ""}
		end if
		
		set parts to my splitText(probeText, "|")
		
		if (count of parts) is not 4 then
			return {"", "", "", false, "Malformed Safari probe response"}
		end if
		
		set firstPart to item 1 of parts
		set generatingPart to item 2 of parts
		set thirdPart to item 3 of parts
		set fourthPart to item 4 of parts
		
		if firstPart is "INVALID" then
			set probeError to my decodeBase64UTF8(thirdPart)
			set rawBlock to my decodeBase64UTF8(fourthPart)
			
			return {"", "", rawBlock, false, probeError}
		end if
		
		set signatureText to my decodeURIComponent(firstPart)
		set requestJSON to my decodeBase64UTF8(thirdPart)
		set rawBlock to my decodeBase64UTF8(fourthPart)
		set isGenerating to (generatingPart is "1")
		
		return {¬
			signatureText, ¬
			requestJSON, ¬
			rawBlock, ¬
			isGenerating, ¬
			""}
		
	on error errorMessage number errorNumber
		return {"", "", "", false, ¬
			"Probe error " & errorNumber & ": " & errorMessage}
	end try
end latestBridgeJobProbe

on latestBridgeBlockSignature(targetWindowId, targetTabIndex)
	set probeResult to my latestBridgeJobProbe(targetWindowId, targetTabIndex)
	return item 1 of probeResult
end latestBridgeBlockSignature

on decodeURIComponent(encodedText)
	if encodedText is "" then return ""
	set pythonCode to ¬
		"import sys, urllib.parse; print(urllib.parse.unquote(sys.argv[1]), end='')"
	return do shell script ¬
		"/usr/bin/python3 -c " & quoted form of pythonCode & ¬
		" " & quoted form of encodedText
end decodeURIComponent

on decodeBase64UTF8(encodedText)
	if encodedText is "" then return ""
	set nonce to (random number from 100000 to 999999) as text
	set encodedPath to "/tmp/bryggan-b64-" & nonce & ".txt"
	set decodedPath to "/tmp/bryggan-b64-" & nonce & ".bin"
	
	try
		my writeUTF8FileAtomic(encodedPath, encodedText)
		do shell script ¬
			"/usr/bin/base64 -D -i " & quoted form of encodedPath & ¬
			" -o " & quoted form of decodedPath
		set decodedText to my readUTF8File(decodedPath)
		my deleteFileIfExists(encodedPath)
		my deleteFileIfExists(decodedPath)
		return decodedText
	on error errorMessage number errorNumber
		my deleteFileIfExists(encodedPath)
		my deleteFileIfExists(decodedPath)
		error errorMessage number errorNumber
	end try
end decodeBase64UTF8

-- MARK: - Runner transport and auditing

on executeRequest(requestJSON, rawBlock, runnerPath, projectRoot, bridgeHome, jobNumber)
	set transportInfo to my createTransportDirectory(bridgeHome, jobNumber)
	set transportAbsolutePath to item 1 of transportInfo
	set transportRelativePath to item 2 of transportInfo
	
	set rawBlockPath to transportAbsolutePath & "/assistant-block.txt"
	set requestPath to transportAbsolutePath & "/request.json"
	set resultPath to transportAbsolutePath & "/result.json"
	set chatResultPath to transportAbsolutePath & "/chat-result.json"
	set runnerStdoutPath to transportAbsolutePath & "/runner-stdout.txt"
	set runnerStderrPath to transportAbsolutePath & "/runner-stderr.txt"
	
	my writeUTF8FileAtomic(rawBlockPath, rawBlock)
	my writeUTF8FileAtomic(requestPath, requestJSON & linefeed)
	
	my logStatus(bridgeHome, ¬
		"JOB " & jobNumber & ¬
		" | Session at " & transportRelativePath)
	
	set runnerCommand to ¬
		"/usr/bin/python3 " & quoted form of runnerPath & ¬
		" --project-root " & quoted form of projectRoot & ¬
		" --audit-root " & quoted form of bridgeHome & ¬
		" --request-file " & quoted form of requestPath & ¬
		" --result-file " & quoted form of resultPath & ¬
		" --session-dir " & quoted form of transportAbsolutePath & ¬
		" --chat-result-file " & quoted form of chatResultPath & ¬
		" --max-chat-chars " & (maxChatResultCharacters as text) & ¬
		" >" & quoted form of runnerStdoutPath & ¬
		" 2>" & quoted form of runnerStderrPath
	
	try
		do shell script runnerCommand
	on error errorMessage number errorNumber
		if not my fileExists(resultPath) then
			set fallbackJSON to my errorJSON("RunnerTransportError", ¬
				errorNumber, ¬
				errorMessage)
			my writeUTF8FileAtomic(resultPath, fallbackJSON & linefeed)
		end if
	end try
	
	if not my fileExists(resultPath) then
		set fallbackJSON to my errorJSON("RunnerTransportError", ¬
			1, ¬
			"Runnern skapade ingen resultatfil.")
		my writeUTF8FileAtomic(resultPath, fallbackJSON & linefeed)
	end if
	
	set resultJSON to my readUTF8File(resultPath)
	
	if resultJSON is "" then
		set resultJSON to my errorJSON("RunnerTransportError", ¬
			1, ¬
			"Runnerns resultatfil var tom.")
		my writeUTF8FileAtomic(resultPath, resultJSON & linefeed)
	end if
	
	return {¬
		resultJSON, ¬
		resultPath, ¬
		transportRelativePath & "/result.json", ¬
		chatResultPath}
end executeRequest

on createTransportDirectory(auditRoot, jobNumber)
	set timestampText to do shell script "/bin/date '+%Y%m%d-%H%M%S'"
	set nonce to (random number from 100000 to 999999) as text
	set directoryName to timestampText & "-job-" & jobNumber & "-" & nonce
	
	set relativePath to ".bridge/sessions/" & directoryName
	set absolutePath to auditRoot & "/" & relativePath
	
	do shell script "/bin/mkdir -p " & quoted form of absolutePath
	return {absolutePath, relativePath}
end createTransportDirectory

on archiveInvalidProbe(auditRoot, rawBlock, probeError)
	set timestampText to do shell script "/bin/date '+%Y%m%d-%H%M%S'"
	set nonce to (random number from 100000 to 999999) as text
	set relativePath to ".bridge/sessions/" & timestampText & "-invalid-" & nonce
	set absolutePath to auditRoot & "/" & relativePath
	
	do shell script "/bin/mkdir -p " & quoted form of absolutePath
	my writeUTF8FileAtomic(absolutePath & "/assistant-block.txt", rawBlock)
	my writeUTF8FileAtomic(absolutePath & "/parse-error.txt", probeError & linefeed)
	
	return relativePath
end archiveInvalidProbe

-- MARK: - Large-result compaction

on collapseJSONWhitespace(jsonText)
	set valueText to jsonText as text
	
	repeat 6 times
		set valueText to my replaceText(linefeed & "  ", linefeed, valueText)
		set valueText to my replaceText(return & "  ", return, valueText)
	end repeat
	
	set valueText to my replaceText(linefeed, "", valueText)
	set valueText to my replaceText(return, "", valueText)
	
	return valueText
end collapseJSONWhitespace

on prepareResultForChat(resultJSON, chatResultPath)
	if my fileExists(chatResultPath) then
		set compactJSON to my readUTF8File(chatResultPath)
		if compactJSON is not "" then return compactJSON
	end if
	
	if (length of resultJSON) is less than or equal to maxChatResultCharacters then
		return my collapseJSONWhitespace(resultJSON)
	end if
	
	return "{" & ¬
		"\"schema_version\":1," & ¬
		"\"status\":\"transport_truncated\"," & ¬
		"\"ok\":false," & ¬
		"\"error\":{" & ¬
		"\"type\":\"ChatTransportLimit\"," & ¬
		"\"message\":\"Resultatet var for stort for att klistras in komplett.\"" & ¬
		"}," & ¬
		"\"bridge_transport\":{" & ¬
		"\"original_characters\":" & ((length of resultJSON) as text) & ¬
		"}" & ¬
		"}"
end prepareResultForChat

-- MARK: - Safari tab handling

on findChatGPTTab(bridgeHome)
	my logDebug(bridgeHome, "DEBUG | findChatGPTTab | Looking for a Safari tab...")
	tell application "Safari"
		activate
		
		if (count of windows) is 0 then
			my logDebug(bridgeHome, "DEBUG | findChatGPTTab | No windows found. Creating one.")
			make new document with properties {URL:targetConversationURL}
			delay 1
			return {id of front window, 1, targetConversationURL}
		end if
		
		-- Prefer the exact conversation.
		repeat with windowNumber from 1 to count of windows
			set safariWindow to window windowNumber
			
			repeat with tabNumber from 1 to count of tabs of safariWindow
				try
					set safariTab to tab tabNumber of safariWindow
					set candidateURL to URL of safariTab
					
					if candidateURL is not missing value and preferredConversationFragment is not "" then
						set candidateText to candidateURL as text
						
						if candidateText contains "chatgpt.com" and candidateText contains preferredConversationFragment then
							set current tab of safariWindow to safariTab
							set wId to id of safariWindow
							my logDebug(bridgeHome, "DEBUG | findChatGPTTab | Found the exact conversation in window ID " & wId & ", tab index " & tabNumber)
							return {wId, tabNumber, candidateText}
						end if
					end if
				end try
			end repeat
		end repeat
		
		-- Otherwise use another tab in the same project.
		repeat with windowNumber from 1 to count of windows
			set safariWindow to window windowNumber
			
			repeat with tabNumber from 1 to count of tabs of safariWindow
				try
					set safariTab to tab tabNumber of safariWindow
					set candidateURL to URL of safariTab
					
					if my isPreferredChatURL(candidateURL) then
						set current tab of safariWindow to safariTab
						set wId to id of safariWindow
						my logDebug(bridgeHome, "DEBUG | findChatGPTTab | Found a project-matching tab in window ID " & wId & ", tab index " & tabNumber)
						return {wId, tabNumber, candidateURL as text}
					end if
				end try
			end repeat
		end repeat
		
		my logDebug(bridgeHome, "DEBUG | findChatGPTTab | No matching tab found, creating one.")
		
		-- Nothing usable is open. Create ONE tab and wait for it to load.
		--
		-- This used to create a tab and return immediately. A fresh tab reports
		-- about:blank until it loads, so the next call did not recognise it and
		-- made another one - tabs forever. Worse when the target URL cannot load
		-- at all: the configured project conversation had become inaccessible to
		-- the logged-in account ("You do not have access to this project"),
		-- so the URL never matched and the loop never terminated.
		--
		-- So: wait for a real URL, and if it never becomes usable, say so
		-- instead of spawning another tab.
		set openURL to targetConversationURL
		
		if openURL is "" then set openURL to "https://" & providerDomain & "/"
		
		my logStatus(bridgeHome, ¬
			"DEBUG | findChatGPTTab | Nothing usable open. Creating ONE tab: " & openURL)
		
		-- Already inside the handler's tell application "Safari" block.
		set safariWindow to front window

		tell safariWindow
			set newTab to make new tab at end of tabs with properties {URL:openURL}
			set current tab to newTab
		end tell

		set createdWindowId to id of safariWindow
		set createdTabIndex to count of tabs of safariWindow
		set waitedSeconds to 0

		repeat
			delay 0.5
			set waitedSeconds to waitedSeconds + 0.5
			set loadedAddress to ""

			try
				set loadedAddress to (URL of tab createdTabIndex of window id createdWindowId) as text
			end try

			if loadedAddress contains providerDomain then
				my logStatus(bridgeHome, ¬
					"DEBUG | findChatGPTTab | Ny flik laddad: " & loadedAddress)

				return {createdWindowId, createdTabIndex, loadedAddress}
			end if

			if waitedSeconds > 25 then
				error "Fliken laddade inte inom 25 sekunder. URL blev: " & loadedAddress & ¬
					"  Om conversation_url pekar pa en pinnad projektkonversation: " & ¬
					"kontrollera inloggningen, eller tom conversation_url och " & ¬
					"fragmenten i config.json."
			end if
		end repeat
	end tell
end findChatGPTTab

on waitForChatGPTTab(bridgeHome)
	repeat
		try
			return my findChatGPTTab(bridgeHome)
		on error
			delay 1
		end try
	end repeat
end waitForChatGPTTab

on isPreferredChatURL(candidateURL)
	-- An EMPTY fragment means "no requirement", not "matches everything".
	--
	-- This was the root cause of the runaway tab creation. The old code was
	--   (urlText contains providerDomain) and (urlText contains fragment)
	-- on the assumption that every string contains the empty string. In
	-- AppleScript it does NOT: `"abc" contains ""` is false. So once the pinned
	-- project conversation was cleared out of config.json, nothing ever matched,
	-- every call fell through to the create branch, and Bryggan opened a tab
	-- each time. Verified 2026-07-27.
	if candidateURL is missing value then return false
	
	set urlText to candidateURL as text
	
	if urlText does not contain providerDomain then return false
	
	if preferredProjectURLFragment is "" then return true
	
	return urlText contains preferredProjectURLFragment
end isPreferredChatURL

on targetStillExists(targetWindowId, targetTabIndex, bridgeHome)
	try
		tell application "Safari"
			if not (exists window id targetWindowId) then
				my logDebug(bridgeHome, "DEBUG | targetStillExists | Window ID " & targetWindowId & " no longer exists.")
				return false
			end if
			
			set safariWindow to window id targetWindowId
			set tabCount to count of tabs of safariWindow
			
			if targetTabIndex is less than 1 or targetTabIndex is greater than tabCount then
				my logDebug(bridgeHome, "DEBUG | targetStillExists | Tab index " & targetTabIndex & " is invalid (the window has " & tabCount & " tabs).")
				return false
			end if
			
			set candidateURL to URL of tab targetTabIndex of safariWindow
		end tell
		
		if candidateURL is missing value then
			my logDebug(bridgeHome, "DEBUG | targetStillExists | Fliken har ingen URL (missing value).")
			return false
		end if
		
		set urlText to candidateURL as text
		
		if not (urlText contains "chatgpt.com") then
			my logDebug(bridgeHome, "DEBUG | targetStillExists | URL matchar inte chatgpt.com: " & urlText)
			return false
		end if
		
		if preferredProjectURLFragment is not "" and (urlText does not contain preferredProjectURLFragment) then
			my logDebug(bridgeHome, "DEBUG | targetStillExists | URL saknar fragment '" & preferredProjectURLFragment & "': " & urlText)
			return false
		end if
		
		return true
	on error errorMessage number errorNumber
		my logDebug(bridgeHome, "DEBUG | targetStillExists | Krasch i AppleScript (" & errorNumber & "): " & errorMessage)
		return false
	end try
end targetStillExists

on runJavaScript(targetWindowId, targetTabIndex, javascriptText)
	tell application "Safari"
		if not (exists window id targetWindowId) then
			error "The Safari window (ID " & targetWindowId & ") no longer exists."
		end if
		
		set safariWindow to window id targetWindowId
		
		if targetTabIndex is less than 1 or targetTabIndex is greater than (count of tabs of safariWindow) then
			error "The Safari tab (index " & targetTabIndex & ") is missing from the window."
		end if
		
		return do JavaScript javascriptText in tab targetTabIndex of safariWindow
	end tell
end runJavaScript

-- MARK: - ChatGPT composer

on composerPickerJS()
	-- Verified live 2026-07-27 against ChatGPT: the page contains TWO elements
	-- answering to prompt-textarea - a visible div.ProseMirror and a HIDDEN
	-- fallback textarea. querySelector returns the first match in DOCUMENT
	-- order, not selector order, so it picked the hidden one: text went into an
	-- invisible element, the editor never saw it, the send button never
	-- rendered, and the controller waited forever.
	--
	-- So: candidates in the order config.json lists them, visible only.
	-- Each picker carries its OWN visibility helper under a distinct name.
	-- A shared `const vis` broke both ways: call sites that used only the send
	-- picker got "vis is not defined", and call sites that used both got a
	-- duplicate-declaration SyntaxError.
	return "const visC=e=>{" & ¬
		" if(!e)return false;" & ¬
		" const s=getComputedStyle(e),r=e.getBoundingClientRect();" & ¬
		" return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;" & ¬
		"};" & ¬
		"const pickComposer=()=>{" & ¬
		" for(const s of " & my selectorArrayJS(providerInputSelectors) & "){" & ¬
		"  for(const e of document.querySelectorAll(s)){if(visC(e))return e;}" & ¬
		" }" & ¬
		" return null;" & ¬
		"};"
end composerPickerJS

on sendButtonPickerJS()
	return "const visS=e=>{" & ¬
		" if(!e)return false;" & ¬
		" const s=getComputedStyle(e),r=e.getBoundingClientRect();" & ¬
		" return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;" & ¬
		"};" & ¬
		"const pickSend=()=>{" & ¬
		" for(const s of " & my selectorArrayJS(providerSendSelectors) & "){" & ¬
		"  for(const e of document.querySelectorAll(s)){if(visS(e))return e;}" & ¬
		" }" & ¬
		" return null;" & ¬
		"};"
end sendButtonPickerJS

on waitForPromptBox(targetWindowId, targetTabIndex)
	set startedAt to current date
	
	repeat
		if ((current date) - startedAt) > composerTimeoutSeconds then
			error "The chat input box did not become available."
		end if
		
		set stateText to my runJavaScript(targetWindowId, ¬
			targetTabIndex, ¬
			"(() => {" & my composerPickerJS() & ¬
			" return pickComposer()?'YES':'NO';})()")
		
		if stateText is "YES" then return
		
		delay pollDelaySeconds
	end repeat
end waitForPromptBox

on sendChatMessage(targetWindowId, targetTabIndex, messageText)
	set messagesBefore to my countChatMessages(targetWindowId, targetTabIndex)
	set attemptNumber to 0
	
	repeat
		set attemptNumber to attemptNumber + 1
		
		set insertResult to my insertComposerText(targetWindowId, targetTabIndex, messageText)
		
		if insertResult is "NO_INPUT" then
			if attemptNumber is greater than or equal to sendAttempts then
				error "Could not find the chat input box."
			end if
		else if insertResult is "EMPTY" then
			if attemptNumber is greater than or equal to sendAttempts then
				error "Texten kom inte in i ChatGPTs textruta."
			end if
		else
			try
				my waitForComposerReady(targetWindowId, targetTabIndex)
				
				set sendResult to my clickSendButton(targetWindowId, targetTabIndex)
				
				if sendResult is "SENT" then
					my confirmMessageLanded(targetWindowId, targetTabIndex, messagesBefore)
					return
				end if
			on error sendError
				if attemptNumber is greater than or equal to sendAttempts then
					error sendError
				end if
			end try
		end if
		
		if attemptNumber is greater than or equal to sendAttempts then
			error "The send button did not become clickable after " & ¬
				attemptNumber & " attempts."
		end if
		
		delay 1
	end repeat
end sendChatMessage

on insertComposerText(targetWindowId, targetTabIndex, messageText)
	return my runJavaScript(targetWindowId, ¬
		targetTabIndex, ¬
		"(() => {" & my composerPickerJS() & ¬
		" const text=" & my javascriptStringLiteral(messageText) & ";" & ¬
		" const input=pickComposer();" & ¬
		" if(!input)return 'NO_INPUT';" & ¬
		" input.focus();" & ¬
		" if(input.tagName==='TEXTAREA'){" & ¬
		"  const setter=Object.getOwnPropertyDescriptor(" & ¬
		"   window.HTMLTextAreaElement.prototype,'value').set;" & ¬
		"  setter.call(input,text);" & ¬
		"  input.dispatchEvent(new InputEvent('input',{bubbles:true}));" & ¬
		" }else{" & ¬
		"  const sel=window.getSelection();" & ¬
		"  const range=document.createRange();" & ¬
		"  range.selectNodeContents(input);" & ¬
		"  sel.removeAllRanges();" & ¬
		"  sel.addRange(range);" & ¬
		"  document.execCommand('insertText',false,text);" & ¬
		" }" & ¬
		" const landed=(input.value!==undefined?input.value:input.innerText)||'';" & ¬
		" return landed.length>0?'OK:'+landed.length:'EMPTY';" & ¬
		"})()")
end insertComposerText

on clickSendButton(targetWindowId, targetTabIndex)
	-- Kimi has no send button; Council dispatches a synthetic Enter instead.
	-- Anything configured send_mode:"enter" goes that route.
	if providerSendMode is "enter" then
		return my runJavaScript(¬
			targetWindowId, ¬
			targetTabIndex, ¬
			"(() => {" & ¬
			my composerPickerJS() & ¬
			" const input=pickComposer();" & ¬
			" if(!input)return 'NO_BUTTON';" & ¬
			" input.focus();" & ¬
			" for(const type of ['keydown','keypress','keyup']){" & ¬
			"  input.dispatchEvent(new KeyboardEvent(type,{key:'Enter'," & ¬
			"   code:'Enter',which:13,keyCode:13,bubbles:true,cancelable:true}));" & ¬
			" }" & ¬
			" return 'SENT';" & ¬
			"})()")
	end if

	return my clickSendButtonProper(targetWindowId, targetTabIndex)
end clickSendButton

on clickSendButtonProper(targetWindowId, targetTabIndex)
	return my runJavaScript(targetWindowId, ¬
		targetTabIndex, ¬
		"(() => {" & my sendButtonPickerJS() & ¬
		" const b=pickSend();" & ¬
		" if(!b)return 'NO_BUTTON';" & ¬
		" if(b.disabled||b.getAttribute('aria-disabled')==='true')return 'DISABLED';" & ¬
		" b.click();" & ¬
		" return 'SENT';" & ¬
		"})()")
end clickSendButton

on countChatMessages(targetWindowId, targetTabIndex)
	try
		set countText to my runJavaScript(targetWindowId, ¬
			targetTabIndex, ¬
			"String(document.querySelectorAll('[data-message-author-role]').length)")
		
		return countText as integer
	on error
		return -1
	end try
end countChatMessages

on confirmMessageLanded(targetWindowId, targetTabIndex, messagesBefore)
	if messagesBefore is -1 then return
	
	set startedAt to current date
	
	repeat
		if ((current date) - startedAt) > 20 then
			error "Meddelandet verkar inte ha skickats till ChatGPT."
		end if
		
		set messagesNow to my countChatMessages(targetWindowId, targetTabIndex)
		if messagesNow is greater than messagesBefore then return
		
		try
			set composerState to my runJavaScript(targetWindowId, ¬
				targetTabIndex, ¬
				"(() => {" & my composerPickerJS() & ¬
				" const i=pickComposer();" & ¬
				" if(!i)return 'NONE';" & ¬
				" const v=(i.value!==undefined?i.value:i.innerText)||'';" & ¬
				" return v.trim().length===0?'EMPTY':'FULL';" & ¬
				"})()")
			
			if composerState is "EMPTY" then return
		end try
		
		delay pollDelaySeconds
	end repeat
end confirmMessageLanded

on javascriptStringLiteral(sourceText)
	set valueText to sourceText as text
	set valueText to my replaceText("\\", "\\\\", valueText)
	set valueText to my replaceText("\"", "\\\"", valueText)
	set valueText to my replaceText(return, "\\n", valueText)
	set valueText to my replaceText(linefeed, "\\n", valueText)
	set valueText to my replaceText(tab, "\\t", valueText)
	return "\"" & valueText & "\""
end javascriptStringLiteral

on waitForComposerReady(targetWindowId, targetTabIndex)
	set startedAt to current date
	set stableReady to 0
	
	repeat
		if ((current date) - startedAt) > composerTimeoutSeconds then
			error "Timed out while pasting into the chat."
		end if
		
		set stateText to my runJavaScript(targetWindowId, ¬
			targetTabIndex, ¬
			"(() => {" & my composerPickerJS() & my sendButtonPickerJS() & ¬
			" const input=pickComposer();" & ¬
			" if(!input)return 'NO_INPUT';" & ¬
			" const root=input.closest('form')||input.parentElement||document;" & ¬
			" const uploading=[...root.querySelectorAll('[role=\"progressbar\"],[aria-busy=\"true\"],[data-state=\"loading\"],.animate-spin')].some(visC);" & ¬
			" if(uploading)return 'UPLOADING';" & ¬
			" if(" & (providerSendMode is "enter") & ")return 'READY';" & ¬
			" const b=pickSend();" & ¬
			" if(!b)return 'NO_BUTTON';" & ¬
			" if(b.disabled||b.getAttribute('aria-disabled')==='true')return 'DISABLED';" & ¬
			" return 'READY';" & ¬
			"})()")
		
		if stateText is "READY" then
			set stableReady to stableReady + 1
			if stableReady is greater than or equal to 2 then return
		else
			set stableReady to 0
		end if
		
		delay pollDelaySeconds
	end repeat
end waitForComposerReady

-- MARK: - Runner verification

on verifyRunner(runnerPath)
	try
		set testOutput to do shell script ¬
			"/usr/bin/python3 " & quoted form of runnerPath & ¬
			" --self-test"
	on error errorMessage number errorNumber
		error "bridge_runner.py failed its self-test (" & ¬
			errorNumber & "): " & errorMessage
	end try
	
	if testOutput does not contain "BRIDGE_RUNNER_SELF_TEST=OK" then
		error "The runner self-test gave an unexpected answer: " & testOutput
	end if
end verifyRunner

on getScriptPath()
	set selfPath to ""
	try
		set selfPath to POSIX path of (path to me)
	end try
	
	if selfPath contains "/Script Editor.app/" or ¬
		selfPath ends with "/Script Editor.app" then
		try
			tell application "Script Editor"
				if (count of documents) > 0 then
					set documentPath to path of front document
					if documentPath is not missing value then
						return POSIX path of documentPath
					end if
				end if
			end tell
		end try
	end if
	
	return selfPath
end getScriptPath

on fileExists(filePath)
	tell application "System Events"
		return exists disk item filePath
	end tell
end fileExists

on parentDirectory(filePath)
	set normalizedPath to my removeTrailingSlash(filePath)
	return do shell script "/usr/bin/dirname " & quoted form of normalizedPath
end parentDirectory

-- MARK: - Logging

on openLogTerminal(auditRoot)
	set bridgeDirectory to auditRoot & "/.bridge"
	set controllerLogPath to bridgeDirectory & "/controller.log"
	set runnerLogPath to bridgeDirectory & "/bridge.log"
	
	set terminalCommand to ¬
		"/bin/mkdir -p " & quoted form of bridgeDirectory & ¬
		"; /usr/bin/touch " & ¬
		quoted form of controllerLogPath & space & ¬
		quoted form of runnerLogPath & ¬
		"; /usr/bin/clear; " & ¬
		"/usr/bin/printf '\\033]0;Bryggan\\007'; " & ¬
		"/bin/echo 'Bryggan " & bridgeVersion & " - live status'; " & ¬
		"/bin/echo 'Controller: " & controllerLogPath & "'; " & ¬
		"/bin/echo 'Runner audit: " & runnerLogPath & "'; " & ¬
		"/bin/echo 'Sessions: " & bridgeDirectory & "/sessions/'; " & ¬
		"/bin/echo; " & ¬
		"/usr/bin/tail -n 100 -f " & ¬
		quoted form of controllerLogPath & space & ¬
		quoted form of runnerLogPath
	
	tell application "Terminal"
		activate
		set logTab to do script terminalCommand
		
		try
			set logTerminalWindowId to id of (first window whose tabs contains logTab)
		on error
			set logTerminalWindowId to 0
		end try
	end tell
end openLogTerminal

on closeLogTerminal()
	-- Close only the window Bryggan opened. Other Terminal windows are the
	-- user's own and are left alone.
	if logTerminalWindowId is 0 then return
	
	try
		tell application "Terminal"
			close (every window whose id is logTerminalWindowId) saving no
		end tell
	end try
end closeLogTerminal

on stopStrayTails(auditRoot)
	-- The tail -f dies with its window, but if the window was detached or moved
	-- the process would linger and keep a file handle on the logs.
	try
		do shell script "/usr/bin/pkill -f " & ¬
			quoted form of ("tail -n 100 -f " & auditRoot & "/.bridge/controller.log")
	end try
end stopStrayTails

on logDebug(auditRoot, messageText)
	-- Tab lookup accounted for 150 of 379 controller lines. Useful while chasing
	-- the runaway-tab bug, noise afterwards. Flip debugLogging to get it back.
	if debugLogging then my logStatus(auditRoot, messageText)
end logDebug

on logStatus(auditRoot, messageText)
	set bridgeDirectory to auditRoot & "/.bridge"
	set controllerLogPath to bridgeDirectory & "/controller.log"
	set timestampText to do shell script "/bin/date '+%Y-%m-%d %H:%M:%S'"
	set statusLine to timestampText & " | " & messageText
	
	do shell script ¬
		"/bin/mkdir -p " & quoted form of bridgeDirectory & ¬
		"; /usr/bin/printf '%s\\n' " & quoted form of statusLine & ¬
		" >> " & quoted form of controllerLogPath
end logStatus

-- MARK: - File and text helpers

on writeUTF8FileAtomic(filePath, fileContent)
	set temporaryPath to filePath & ".tmp-" & ((random number from 100000 to 999999) as text)
	my writeUTF8File(temporaryPath, fileContent)
	do shell script "/bin/mv -f " & quoted form of temporaryPath & " " & quoted form of filePath
end writeUTF8FileAtomic

on writeUTF8File(filePath, fileContent)
	set fileReference to open for access POSIX file filePath with write permission
	try
		set eof fileReference to 0
		write fileContent to fileReference as «class utf8»
		close access fileReference
	on error errorMessage number errorNumber
		try
			close access fileReference
		end try
		error errorMessage number errorNumber
	end try
end writeUTF8File

on readUTF8File(filePath)
	set fileReference to missing value
	try
		set fileReference to open for access POSIX file filePath
		set fileContent to read fileReference as «class utf8»
		close access fileReference
		return fileContent as text
	on error
		if fileReference is not missing value then
			try
				close access fileReference
			end try
		end if
		return ""
	end try
end readUTF8File

on deleteFileIfExists(filePath)
	try
		do shell script "/bin/rm -f " & quoted form of filePath
	end try
end deleteFileIfExists

on splitText(sourceText, delimiterText)
	set oldDelimiters to AppleScript's text item delimiters
	try
		set AppleScript's text item delimiters to delimiterText
		set resultItems to text items of sourceText
		set AppleScript's text item delimiters to oldDelimiters
		return resultItems
	on error errorMessage number errorNumber
		set AppleScript's text item delimiters to oldDelimiters
		error errorMessage number errorNumber
	end try
end splitText

on removeTrailingSlash(inputText)
	set valueText to inputText as text
	repeat while valueText ends with "/" and (length of valueText) > 1
		set valueText to text 1 thru -2 of valueText
	end repeat
	return valueText
end removeTrailingSlash

on jsonEscape(inputText)
	set valueText to inputText as text
	set valueText to my replaceText("\\", "\\\\", valueText)
	set valueText to my replaceText("\"", "\\\"", valueText)
	set valueText to my replaceText(return, "\\n", valueText)
	set valueText to my replaceText(linefeed, "\\n", valueText)
	set valueText to my replaceText(tab, "\\t", valueText)
	return valueText
end jsonEscape

on replaceText(findText, replacementText, sourceText)
	set oldDelimiters to AppleScript's text item delimiters
	try
		set AppleScript's text item delimiters to findText
		set textItems to text items of sourceText
		set AppleScript's text item delimiters to replacementText
		set joinedText to textItems as text
		set AppleScript's text item delimiters to oldDelimiters
		return joinedText
	on error errorMessage number errorNumber
		set AppleScript's text item delimiters to oldDelimiters
		error errorMessage number errorNumber
	end try
end replaceText

on errorJSON(errorType, errorNumber, errorMessage)
	return "{" & ¬
		"\"schema_version\":1," & ¬
		"\"id\":null," & ¬
		"\"action\":null," & ¬
		"\"status\":\"error\"," & ¬
		"\"ok\":false," & ¬
		"\"error\":{" & ¬
		"\"type\":\"" & my jsonEscape(errorType) & "\"," & ¬
		"\"number\":" & errorNumber & "," & ¬
		"\"message\":\"" & my jsonEscape(errorMessage) & "\"" & ¬
		"}" & ¬
		"}"
end errorJSON
