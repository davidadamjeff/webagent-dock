-- Bryggan 5.0
--
-- Robust signature-based Safari listener for bridge_runner.py.
--
-- Bryggan is started deliberately, when David wants ChatGPT to take over the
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
-- Accessibility requirement:
-- Script Editor/Bryggan must be allowed to control Safari through System Events.

use scripting additions

property bridgeName : "Bryggan"
property bridgeVersion : "5.0"

-- Set from config.json by askTarget(). A hardcoded conversation id is stale the
-- moment a new conversation is started, and it fails at the worst possible time.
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
		error "Kunde inte fastställa Bryggans sökväg. Spara AppleScriptet först."
	end if
	
	set bridgeHome to my parentDirectory(scriptPath)
	set runnerPath to bridgeHome & "/bridge_runner.py"
	set configReaderPath to bridgeHome & "/bryggan_config.py"

	if not my fileExists(runnerPath) then
		error "bridge_runner.py saknas bredvid Bryggan: " & runnerPath
	end if

	if not my fileExists(configReaderPath) then
		error "bryggan_config.py saknas bredvid Bryggan: " & configReaderPath
	end if

	my verifyRunner(runnerPath)

	-- Which project is this handover about? This is the FIRST question, before
	-- Safari is touched, because everything after it depends on the answer:
	-- the project root, the handshake, the brief, and often the conversation.
	set targetInfoList to my askTarget(configReaderPath)

	set targetId to item 1 of targetInfoList
	set projectRoot to item 2 of targetInfoList
	set handshakePath to item 3 of targetInfoList
	set handoverMode to item 4 of targetInfoList
	set handoverScope to item 5 of targetInfoList
	set targetLabel to item 6 of targetInfoList

	my pruneOldSessions(runnerPath, bridgeHome)

	my openLogTerminal(bridgeHome)
	my logStatus(bridgeHome, "START | Bryggan " & bridgeVersion)
	my logStatus(bridgeHome, "RUNNER | Self-test OK | " & runnerPath)
	my logStatus(bridgeHome, "HOME | " & bridgeHome)
	my logStatus(bridgeHome, "TARGET | " & targetId & " | " & targetLabel)
	my logStatus(bridgeHome, "PROJECT | " & projectRoot)
	my logStatus(bridgeHome, ¬
		"HANDOVER | mode=" & handoverMode & " | scope=" & handoverScope)

	set briefText to my generateBrief(¬
		configReaderPath, targetId, projectRoot, handoverMode, handoverScope)

	set targetInfo to my findChatGPTTab()
	set targetWindowIndex to item 1 of targetInfo
	set targetTabIndex to item 2 of targetInfo
	set targetURL to item 3 of targetInfo

	my waitForPromptBox(targetWindowIndex, targetTabIndex)
	my logStatus(bridgeHome, "CHAT | Connected to " & targetURL)

	-- Ignore a complete BRIDGE block already visible at startup.
	set lastHandledSignature to my latestBridgeBlockSignature(¬
		targetWindowIndex, targetTabIndex)

	set handshakeText to my buildHandshake(¬
		bridgeHome, ¬
		handshakePath, ¬
		runnerPath, ¬
		projectRoot, ¬
		targetURL, ¬
		briefText)
	
	my sendChatMessage(¬
		targetWindowIndex, ¬
		targetTabIndex, ¬
		handshakeText)
	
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
	
	repeat
		try
			if not my targetStillExists(¬
				targetWindowIndex, targetTabIndex) then
				
				my logStatus(bridgeHome, ¬
					"CHAT | Tab disappeared; searching again")
				
				set targetInfo to my waitForChatGPTTab()
				set targetWindowIndex to item 1 of targetInfo
				set targetTabIndex to item 2 of targetInfo
				set targetURL to item 3 of targetInfo
				
				set lastHandledSignature to my latestBridgeBlockSignature(¬
					targetWindowIndex, targetTabIndex)
				
				set candidateSignature to ""
				set candidateRequestJSON to ""
				set candidateRawBlock to ""
				set candidateStableCount to 0
				
				my logStatus(bridgeHome, ¬
					"CHAT | Reattached to " & targetURL)
			end if
			
			set probeResult to my latestBridgeJobProbe(¬
				targetWindowIndex, targetTabIndex)
			
			set blockSignature to item 1 of probeResult
			set requestJSON to item 2 of probeResult
			set rawBlock to item 3 of probeResult
			set isGenerating to item 4 of probeResult
			set probeError to item 5 of probeResult
			
			if probeError is not "" then
				set invalidKey to probeError & ":" & ((length of rawBlock) as text)
				
				if invalidKey is not lastInvalidProbeKey then
					set lastInvalidProbeKey to invalidKey
					
					set invalidArchive to my archiveInvalidProbe(¬
						bridgeHome, rawBlock, probeError)
					
					my logStatus(bridgeHome, ¬
						"PROBE_INVALID_JSON | " & probeError & ¬
						" | archived=" & invalidArchive)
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
						
						-- Mark before execution to prevent duplicate execution.
						set lastHandledSignature to candidateSignature
						set jobNumber to jobNumber + 1
						
						my logStatus(bridgeHome, ¬
							"JOB " & jobNumber & ¬
							" | Stable validated BRIDGE block")
						
						set executionResult to my executeRequest(¬
							candidateRequestJSON, ¬
							candidateRawBlock, ¬
							runnerPath, ¬
							projectRoot, ¬
							bridgeHome, ¬
							jobNumber)
						
						set resultJSON to item 1 of executionResult
						set resultAbsolutePath to item 2 of executionResult
						set resultRelativePath to item 3 of executionResult
						set chatResultPath to item 4 of executionResult

						set chatResultJSON to my prepareResultForChat(¬
							resultJSON, ¬
							chatResultPath)
						
						my logStatus(bridgeHome, ¬
							"JOB " & jobNumber & ¬
							" | Sending BRIDGE_RESULT")
						
						my sendChatMessage(¬
							targetWindowIndex, ¬
							targetTabIndex, ¬
							"BRIDGE_RESULT:" & linefeed & chatResultJSON)
						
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
		
		delay pollDelaySeconds
	end repeat
end runBridge

-- MARK: - Target selection

on askTarget(configReaderPath)
	-- Returns {id, root, handshakePath, mode, scope, label}.
	--
	-- This is the first thing that happens, before Safari is touched. Bryggan
	-- used to belong to one repository; it now serves several, so the handover
	-- has to start by asking WHICH one. Everything downstream - project root,
	-- handshake, brief, and often the ChatGPT conversation itself - follows
	-- from the answer.
	set listing to my readConfig(configReaderPath, {"list-targets"})

	if listing is "" then
		error "config.json innehåller inga targets."
	end if

	set targetRecords to my splitText(listing, "|~~|")
	set targetIds to {}
	set targetLabels to {}

	repeat with recordText in targetRecords
		set fieldItems to my splitText(recordText as text, "|~|")

		if (count of fieldItems) is greater than or equal to 2 then
			set end of targetIds to item 1 of fieldItems
			set end of targetLabels to item 2 of fieldItems
		end if
	end repeat

	if (count of targetLabels) is 0 then
		error "Kunde inte läsa några targets ur config.json."
	end if

	set chosenLabels to choose from list targetLabels ¬
		with prompt "Vad ska ChatGPT ta över?" ¬
		default items {item 1 of targetLabels} ¬
		with title bridgeName

	if chosenLabels is false then error number -128

	set chosenLabel to item 1 of chosenLabels
	set chosenId to ""

	repeat with index from 1 to count of targetLabels
		if (item index of targetLabels) is chosenLabel then
			set chosenId to item index of targetIds
		end if
	end repeat

	if chosenId is "" then error "Kunde inte matcha valet mot en target."

	set detail to my readConfig(configReaderPath, {"target", chosenId})
	set detailItems to my splitText(detail, "|~|")

	if (count of detailItems) is less than 9 then
		error "Ofullständig targetdefinition för " & chosenId & "."
	end if

	set targetRoot to item 3 of detailItems
	set handshakePath to item 4 of detailItems
	set modesText to item 5 of detailItems
	set askRoot to (item 6 of detailItems is "1")

	set targetConversationURL to item 7 of detailItems
	set preferredProjectURLFragment to item 8 of detailItems
	set preferredConversationFragment to item 9 of detailItems

	if askRoot then
		set targetRoot to my askForRoot(configReaderPath, targetRoot)
	end if

	set rootVerdict to my readConfig(configReaderPath, {"check-root", targetRoot})

	if rootVerdict does not start with "OK" then
		error rootVerdict
	end if

	set chosenMode to ""

	if modesText is not "" then
		set modeOptions to my splitText(modesText, ",")

		set modeChoice to choose from list modeOptions ¬
			with prompt "Vilket läge?" ¬
			default items {item 1 of modeOptions} ¬
			with title bridgeName

		if modeChoice is false then error number -128

		set chosenMode to item 1 of modeChoice
	end if

	set scopeReply to display dialog ¬
		"Kort beskrivning av vad ChatGPT ska göra." & linefeed & ¬
		"Lämna tomt om du hellre säger det i chatten." & linefeed & linefeed & ¬
		"Target: " & chosenLabel & linefeed & ¬
		"Katalog: " & targetRoot ¬
		default answer "" ¬
		with title bridgeName ¬
		buttons {"Avbryt", "Starta"} ¬
		default button "Starta"

	if button returned of scopeReply is "Avbryt" then error number -128

	return {chosenId, targetRoot, handshakePath, chosenMode, ¬
		text returned of scopeReply, chosenLabel}
end askTarget

on askForRoot(configReaderPath, startRoot)
	-- The free target picks its directory at run time. Loop until the choice
	-- passes the root guard, so a slip does not end the handover.
	repeat
		try
			set startFolder to POSIX file startRoot as alias
		on error
			set startFolder to path to home folder
		end try

		set chosenFolder to choose folder ¬
			with prompt "Välj katalogen ChatGPT ska arbeta i:" ¬
			default location startFolder

		set chosenPath to my removeTrailingSlash(POSIX path of chosenFolder)

		set verdict to my readConfig(configReaderPath, {"check-root", chosenPath})

		if verdict starts with "OK" then return chosenPath

		display alert bridgeName message verdict as warning
	end repeat
end askForRoot

on readConfig(configReaderPath, argumentList)
	set commandText to "/usr/bin/python3 " & quoted form of configReaderPath

	repeat with argumentValue in argumentList
		set commandText to commandText & " " & quoted form of (argumentValue as text)
	end repeat

	try
		return do shell script commandText
	on error errorMessage number errorNumber
		error "config.json kunde inte läsas (" & errorNumber & "): " & errorMessage
	end try
end readConfig

on generateBrief(configReaderPath, targetId, projectRoot, handoverMode, handoverScope)
	-- Best effort on purpose. If the brief cannot be produced, that must not
	-- stop the handover - it runs precisely when things are already awkward.
	try
		set briefSpec to my readConfig(configReaderPath, ¬
			{"brief", targetId, "--root", projectRoot})
	on error
		return "(Ingen lägesbild konfigurerad för " & targetId & ".)"
	end try

	if briefSpec is "" then
		return "(Ingen lägesbild konfigurerad för " & targetId & ".)"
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
		return "(Lägesbilden kunde inte genereras: " & errorMessage & ")"
	end try
end generateBrief

-- MARK: - Handshake

on buildHandshake(bridgeHome, handshakePath, runnerPath, projectRoot, targetURL, briefText)
	if my fileExists(handshakePath) then
		set templateText to my readUTF8File(handshakePath)
	else
		set templateText to my fallbackHandshakeTemplate()
	end if

	-- The protocol section is shared by every profile, so it lives in one file
	-- rather than being copy-pasted into each handshake and drifting.
	set protocolPath to bridgeHome & "/profiles/_protocol.md"
	set protocolText to ""

	if my fileExists(protocolPath) then
		set protocolText to my readUTF8File(protocolPath)
	end if

	set templateText to my replaceText("{{PROTOCOL}}", protocolText, templateText)
	set templateText to my replaceText("{{BRIEF}}", briefText, templateText)
	set templateText to my replaceText("{{BRIDGE_HOME}}", bridgeHome, templateText)
	set templateText to my replaceText("{{RUNNER_PATH}}", runnerPath, templateText)
	set templateText to my replaceText("{{PROJECT_ROOT}}", projectRoot, templateText)
	set templateText to my replaceText("{{TARGET_URL}}", targetURL, templateText)
	set templateText to my replaceText("{{VERSION}}", bridgeVersion, templateText)

	return templateText
end buildHandshake

on fallbackHandshakeTemplate()
	-- Deliberately minimal. The profile handshake is the real prompt; this only
	-- has to keep the bridge usable if that file is missing.
	return "BRYGGAN ÄR ANSLUTEN" & linefeed & linefeed & ¬
		"När en lokal operation behövs ska hela svaret vara exakt en fenced kodruta:" & linefeed & linefeed & ¬
		"BRIDGE:" & linefeed & ¬
		"{\"schema_version\":1,\"id\":\"kort-unikt-id\",\"action\":\"exec\",\"argv\":[\"/bin/pwd\"],\"cwd\":\".\"}" & linefeed & ¬
		":END:" & linefeed & linefeed & ¬
		"Actions: exec, shell, write_file, replace_in_file, read_file, list_dir, search, stat, ping." & linefeed & linefeed & ¬
		"{{PROTOCOL}}" & linefeed & linefeed & ¬
		"Projektrot: {{PROJECT_ROOT}}" & linefeed & linefeed & ¬
		"{{BRIEF}}"
end fallbackHandshakeTemplate

-- MARK: - Retention

on pruneOldSessions(runnerPath, bridgeHome)
	-- Best effort: a failed prune must never stop a handover.
	try
		do shell script ¬
			"/usr/bin/python3 " & quoted form of runnerPath & ¬
			" --audit-root " & quoted form of bridgeHome & ¬
			" --prune-days " & bridgeRetentionDays
	end try
end pruneOldSessions

-- MARK: - Validated Safari probe

on latestBridgeJobProbe(targetWindowIndex, targetTabIndex)
	-- The block is extracted BETWEEN the markers rather than by requiring the
	-- text to start and end with them. Verified live 2026-07-27: ChatGPT appends
	-- its own UI text to innerText - a collapsed long message reads as
	-- "...\nVisa mer", and a code block can carry a "Copy" label. A strict
	-- endsWith(':END:') rejected a perfectly good request as invalid JSON. That
	-- was fail-closed, so nothing unsafe ran, but it also meant the bridge
	-- silently refused to work on long requests.
	try
		set javascriptText to ¬
			"(() => {" & ¬
			" const visible=e=>{" & ¬
			"  if(!e)return false;" & ¬
			"  const s=getComputedStyle(e);" & ¬
			"  const r=e.getBoundingClientRect();" & ¬
			"  return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;" & ¬
			" };" & ¬
			" const toB64=s=>{" & ¬
			"  const bytes=new TextEncoder().encode(s);" & ¬
			"  let bin='';" & ¬
			"  for(let i=0;i<bytes.length;i+=8192){" & ¬
			"   bin+=String.fromCharCode(...bytes.subarray(i,i+8192));" & ¬
			"  }" & ¬
			"  return btoa(bin);" & ¬
			" };" & ¬
			" const turns=[...document.querySelectorAll('[data-message-author-role]')];" & ¬
			" if(!turns.length)return '';" & ¬
			" const msg=turns[turns.length-1];" & ¬
			" if(msg.getAttribute('data-message-author-role')!=='assistant')return '';" & ¬
			" const blocks=[...msg.querySelectorAll('pre code')];" & ¬
			" if(!blocks.length)return '';" & ¬
			" const blockIndex=blocks.length-1;" & ¬
			" const text=(blocks[blockIndex].innerText||blocks[blockIndex].textContent||'').trim();" & ¬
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
			" const holder=msg.closest('[data-message-id]')||msg;" & ¬
			" const messageId=holder.getAttribute('data-message-id')" & ¬
			"  ||msg.getAttribute('data-message-id')" & ¬
			"  ||String(turns.indexOf(msg));" & ¬
			" const signature=messageId+':'+blockIndex+':'+canonical.length+':'+(hash>>>0).toString(16);" & ¬
			" const stopSelectors=[" & ¬
			"  'button[data-testid=\"stop-button\"]'," & ¬
			"  'button[aria-label*=\"Stop generating\"]'," & ¬
			"  'button[aria-label*=\"Avbryt generering\"]'," & ¬
			"  'button[aria-label=\"Stop\"]'" & ¬
			" ];" & ¬
			" const generating=[...document.querySelectorAll(stopSelectors.join(','))].some(visible);" & ¬
			" return encodeURIComponent(signature)+'|'+(generating?'1':'0')+'|'+toB64(canonical)+'|'+toB64(text);" & ¬
			"})()"
		
		set probeText to my runJavaScript(¬
			targetWindowIndex, targetTabIndex, javascriptText)
		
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

on latestBridgeBlockSignature(targetWindowIndex, targetTabIndex)
	set probeResult to my latestBridgeJobProbe(¬
		targetWindowIndex, targetTabIndex)
	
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
	set transportInfo to my createTransportDirectory(¬
		bridgeHome, jobNumber)
	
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

	-- --session-dir makes the runner write its audit trail here instead of
	-- creating a second one under .bridge/sessions. There used to be two
	-- directories per job with overlapping contents; now there is one.
	-- --chat-result-file makes the runner produce the chat-sized copy too.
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
			set fallbackJSON to my errorJSON(¬
				"RunnerTransportError", ¬
				errorNumber, ¬
				errorMessage)
			
			my writeUTF8FileAtomic(resultPath, fallbackJSON & linefeed)
		end if
	end try
	
	if not my fileExists(resultPath) then
		set fallbackJSON to my errorJSON(¬
			"RunnerTransportError", ¬
			1, ¬
			"Runnern skapade ingen resultatfil.")
		
		my writeUTF8FileAtomic(resultPath, fallbackJSON & linefeed)
	end if
	
	set resultJSON to my readUTF8File(resultPath)
	
	if resultJSON is "" then
		set resultJSON to my errorJSON(¬
			"RunnerTransportError", ¬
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
	set timestampText to do shell script ¬
		"/bin/date '+%Y%m%d-%H%M%S'"
	
	set nonce to (random number from 100000 to 999999) as text
	
	set directoryName to ¬
		timestampText & "-job-" & jobNumber & "-" & nonce
	
	-- .bridge/sessions, not .bridge/transport: one audit spine, so that
	-- bridge_runner.py --prune-days can actually retire old jobs.
	set relativePath to ".bridge/sessions/" & directoryName
	set absolutePath to auditRoot & "/" & relativePath
	
	do shell script "/bin/mkdir -p " & quoted form of absolutePath
	
	return {absolutePath, relativePath}
end createTransportDirectory

on archiveInvalidProbe(auditRoot, rawBlock, probeError)
	set timestampText to do shell script ¬
		"/bin/date '+%Y%m%d-%H%M%S'"
	
	set nonce to (random number from 100000 to 999999) as text
	
	set relativePath to ¬
		".bridge/sessions/" & timestampText & ¬
		"-invalid-" & nonce
	
	set absolutePath to auditRoot & "/" & relativePath
	
	do shell script "/bin/mkdir -p " & quoted form of absolutePath
	
	my writeUTF8FileAtomic(¬
		absolutePath & "/assistant-block.txt", rawBlock)
	
	my writeUTF8FileAtomic(¬
		absolutePath & "/parse-error.txt", probeError & linefeed)
	
	return relativePath
end archiveInvalidProbe

-- MARK: - Large-result compaction

on collapseJSONWhitespace(jsonText)
	-- Last-resort de-indenter for the fallback path. Removes the newline+spaces
	-- runs that ProseMirror would turn into non-breaking spaces. Deliberately
	-- naive: it does not parse, so a string value containing a newline followed
	-- by spaces would also be collapsed. Acceptable here because the runner's
	-- own compact copy is what is normally used; this only runs when that file
	-- is missing, where posting unparseable JSON is the worse outcome.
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
	-- The runner produces the chat copy itself (--chat-result-file). This used
	-- to assemble a 60-line Python program as an AppleScript string literal and
	-- write it to disk on every oversized result, which is exactly the
	-- generate-code-through-a-string-parser pattern Bryggan exists to avoid.
	--
	-- The runner's copy is used ALWAYS, not only when the result is large.
	-- Verified live 2026-07-27: result.json is pretty-printed for human reading,
	-- and pretty-printed JSON does not survive ChatGPT's composer - ProseMirror
	-- converts each run of indentation spaces into U+00A0, and JSON.parse then
	-- fails with "Unrecognized token ' '". The runner's copy is compact, so
	-- there are no consecutive spaces to convert.
	if my fileExists(chatResultPath) then
		set compactJSON to my readUTF8File(chatResultPath)

		if compactJSON is not "" then return compactJSON
	end if

	-- Fallback: no chat copy on disk. Strip the indentation ourselves rather
	-- than posting something the receiver cannot parse.
	if (length of resultJSON) is less than or equal to ¬
		maxChatResultCharacters then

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

on findChatGPTTab()
	tell application "Safari"
		activate
		
		if (count of windows) is 0 then
			make new document with properties {URL:targetConversationURL}
			delay 1
			return {1, 1, targetConversationURL}
		end if
		
		-- Prefer the exact conversation.
		repeat with windowNumber from 1 to count of windows
			set safariWindow to window windowNumber
			
			repeat with tabNumber from 1 to count of tabs of safariWindow
				try
					set safariTab to tab tabNumber of safariWindow
					set candidateURL to URL of safariTab
					
					if candidateURL is not missing value and ¬
						preferredConversationFragment is not "" then
						set candidateText to candidateURL as text

						-- Guard on chatgpt.com too: an empty fragment would
						-- otherwise match literally any tab, because in
						-- AppleScript every string contains "".
						if candidateText contains "chatgpt.com" and ¬
							candidateText contains preferredConversationFragment then
							set current tab of safariWindow to safariTab
							return {windowNumber, tabNumber, candidateText}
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
						return {windowNumber, tabNumber, candidateURL as text}
					end if
				end try
			end repeat
		end repeat
		
		-- Open the configured conversation.
		set safariWindow to front window
		
		tell safariWindow
			set newTab to make new tab at end of tabs with properties {URL:targetConversationURL}
			set current tab to newTab
			set newTabIndex to count of tabs
		end tell
		
		return {1, newTabIndex, targetConversationURL}
	end tell
end findChatGPTTab

on waitForChatGPTTab()
	repeat
		try
			return my findChatGPTTab()
		on error
			delay 1
		end try
	end repeat
end waitForChatGPTTab

on isPreferredChatURL(candidateURL)
	if candidateURL is missing value then return false
	
	set urlText to candidateURL as text
	
	return (urlText contains "chatgpt.com") and ¬
		(urlText contains preferredProjectURLFragment)
end isPreferredChatURL

on targetStillExists(targetWindowIndex, targetTabIndex)
	try
		tell application "Safari"
			if targetWindowIndex is less than 1 or ¬
				targetWindowIndex is greater than count of windows then
				return false
			end if
			
			set safariWindow to window targetWindowIndex
			
			if targetTabIndex is less than 1 or ¬
				targetTabIndex is greater than count of tabs of safariWindow then
				return false
			end if
			
			set candidateURL to URL of tab targetTabIndex of safariWindow
		end tell
		
		return my isPreferredChatURL(candidateURL)
	on error
		return false
	end try
end targetStillExists

on runJavaScript(targetWindowIndex, targetTabIndex, javascriptText)
	tell application "Safari"
		if targetWindowIndex is less than 1 or ¬
			targetWindowIndex is greater than count of windows then
			error "Safari-fönstret finns inte längre."
		end if
		
		set safariWindow to window targetWindowIndex
		
		if targetTabIndex is less than 1 or ¬
			targetTabIndex is greater than count of tabs of safariWindow then
			error "Safari-fliken finns inte längre."
		end if
		
		return do JavaScript javascriptText in ¬
			tab targetTabIndex of safariWindow
	end tell
end runJavaScript

-- MARK: - ChatGPT composer

on composerPickerJS()
	-- Verified against live ChatGPT 2026-07-27: the page contains TWO elements
	-- answering to prompt-textarea.
	--
	--   <div  id="prompt-textarea" class="ProseMirror" contenteditable>  visible
	--   <textarea name="prompt-textarea" class="...fallbackTextarea">    HIDDEN
	--
	-- The old selector was '#prompt-textarea, textarea, [contenteditable="true"]'
	-- passed to querySelector, which returns the first match in DOCUMENT order,
	-- not selector order - so it picked the hidden fallback textarea. Text went
	-- into an invisible element, ProseMirror never saw it, the send button never
	-- rendered, and the controller waited forever. ask_llm.py already avoids
	-- this: it lists only '#prompt-textarea' and picks in selector order.
	--
	-- So: try candidates in priority order, and require the element to be
	-- visible. Returns null rather than something unusable.
	return "const pickComposer=()=>{" & ¬
		" const vis=e=>{" & ¬
		"  if(!e)return false;" & ¬
		"  const s=getComputedStyle(e),r=e.getBoundingClientRect();" & ¬
		"  return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;" & ¬
		" };" & ¬
		" const sels=['div#prompt-textarea','#prompt-textarea'," & ¬
		"  '[contenteditable=\"true\"]','textarea'];" & ¬
		" for(const s of sels){" & ¬
		"  for(const e of document.querySelectorAll(s)){" & ¬
		"   if(vis(e))return e;" & ¬
		"  }" & ¬
		" }" & ¬
		" return null;" & ¬
		"};"
end composerPickerJS

on sendButtonPickerJS()
	-- data-testid is language-independent; this account's UI is sv-SE, so the
	-- aria-label fallbacks must cover Swedish too. Ordered, visible-only.
	return "const pickSend=()=>{" & ¬
		" const vis=e=>{" & ¬
		"  if(!e)return false;" & ¬
		"  const s=getComputedStyle(e),r=e.getBoundingClientRect();" & ¬
		"  return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;" & ¬
		" };" & ¬
		" const sels=['[data-testid=\"send-button\"]'," & ¬
		"  'button[aria-label*=\"Skicka\"]','button[aria-label*=\"Send\"]'];" & ¬
		" for(const s of sels){" & ¬
		"  for(const e of document.querySelectorAll(s)){" & ¬
		"   if(vis(e))return e;" & ¬
		"  }" & ¬
		" }" & ¬
		" return null;" & ¬
		"};"
end sendButtonPickerJS

on waitForPromptBox(targetWindowIndex, targetTabIndex)
	set startedAt to current date
	
	repeat
		if ((current date) - startedAt) > composerTimeoutSeconds then
			error "ChatGPTs textruta blev inte tillgänglig."
		end if
		
		set stateText to my runJavaScript(¬
			targetWindowIndex, ¬
			targetTabIndex, ¬
			"(() => {" & my composerPickerJS() & ¬
			" return pickComposer()?'YES':'NO';})()")
		
		if stateText is "YES" then return
		
		delay pollDelaySeconds
	end repeat
end waitForPromptBox

on sendChatMessage(targetWindowIndex, targetTabIndex, messageText)
	-- Text is inserted with execCommand('insertText'), the technique ask_llm.py
	-- settled on for the same composer. The old path set the clipboard and sent
	-- Cmd+V through System Events, which hijacked whatever David had copied,
	-- required Safari to be frontmost, raced with him typing, and collided with
	-- ask_llm.py's own image paste - the clipboard is global across browsers.
	--
	-- insertText goes through the same input pipeline a keystroke does, so
	-- ProseMirror's own handlers still fire and React sees the change.

	set messagesBefore to my countChatMessages(targetWindowIndex, targetTabIndex)

	set insertResult to my runJavaScript(¬
		targetWindowIndex, ¬
		targetTabIndex, ¬
		"(() => {" & ¬
		my composerPickerJS() & ¬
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

	if insertResult is "NO_INPUT" then
		error "Hittade inte ChatGPTs textruta."
	end if

	if insertResult is "EMPTY" then
		error "Texten kom inte in i ChatGPTs textruta."
	end if

	my waitForComposerReady(targetWindowIndex, targetTabIndex)

	set sendResult to my runJavaScript(¬
		targetWindowIndex, ¬
		targetTabIndex, ¬
		"(() => {" & ¬
		my sendButtonPickerJS() & ¬
		" const b=pickSend();" & ¬
		" if(!b)return 'NO';" & ¬
		" if(b.disabled||b.getAttribute('aria-disabled')==='true')return 'NO';" & ¬
		" b.click();" & ¬
		" return 'SENT';" & ¬
		"})()")

	if sendResult is not "SENT" then
		error "ChatGPTs sändknapp blev inte klickbar."
	end if

	my confirmMessageLanded(¬
		targetWindowIndex, targetTabIndex, messagesBefore)
end sendChatMessage

on countChatMessages(targetWindowIndex, targetTabIndex)
	try
		set countText to my runJavaScript(¬
			targetWindowIndex, ¬
			targetTabIndex, ¬
			"String(document.querySelectorAll('[data-message-author-role]').length)")

		return countText as integer
	on error
		return -1
	end try
end countChatMessages

on confirmMessageLanded(targetWindowIndex, targetTabIndex, messagesBefore)
	-- Clicking send used to be the end of it. If ProseMirror swallowed the
	-- input, the controller then sat waiting forever for a reply to a message
	-- that was never sent - a silent hang, which is the worst failure mode for
	-- something you reach for when you are already blocked.
	if messagesBefore is -1 then return

	set startedAt to current date

	repeat
		if ((current date) - startedAt) > 20 then
			error "Meddelandet verkar inte ha skickats till ChatGPT."
		end if

		set messagesNow to my countChatMessages(¬
			targetWindowIndex, targetTabIndex)

		if messagesNow is greater than messagesBefore then return

		-- Second, independent signal. A long conversation can be virtualised,
		-- so the turn count is not always reliable; an emptied composer after a
		-- successful send click is. Either one is enough.
		try
			set composerState to my runJavaScript(¬
				targetWindowIndex, ¬
				targetTabIndex, ¬
				"(() => {" & ¬
				my composerPickerJS() & ¬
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
	-- Build a JS string literal safely. The text is arbitrary - it contains the
	-- brief, JSON results, quotes and newlines - and it is about to cross the
	-- AppleScript/JavaScript boundary, which is exactly where Bryggan's
	-- predecessor kept getting destroyed.
	set valueText to sourceText as text

	set valueText to my replaceText("\\", "\\\\", valueText)
	set valueText to my replaceText("\"", "\\\"", valueText)
	set valueText to my replaceText(return, "\\n", valueText)
	set valueText to my replaceText(linefeed, "\\n", valueText)
	set valueText to my replaceText(tab, "\\t", valueText)

	return "\"" & valueText & "\""
end javascriptStringLiteral

on waitForComposerReady(targetWindowIndex, targetTabIndex)
	set startedAt to current date
	set stableReady to 0
	
	repeat
		if ((current date) - startedAt) > composerTimeoutSeconds then
			error "Tidsgränsen överskreds vid inklistring i ChatGPT."
		end if
		
		set stateText to my runJavaScript(¬
			targetWindowIndex, ¬
			targetTabIndex, ¬
			"(() => {" & ¬
			my composerPickerJS() & ¬
			my sendButtonPickerJS() & ¬
			" const input=pickComposer();" & ¬
			" if(!input)return 'NO_INPUT';" & ¬
			" const root=input.closest('form')||input.parentElement||document;" & ¬
			" const visible=e=>{" & ¬
			"  if(!e)return false;" & ¬
			"  const s=getComputedStyle(e),r=e.getBoundingClientRect();" & ¬
			"  return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;" & ¬
			" };" & ¬
			" const uploading=[...root.querySelectorAll('[role=\"progressbar\"],[aria-busy=\"true\"],[data-state=\"loading\"],.animate-spin')].some(visible);" & ¬
			" if(uploading)return 'UPLOADING';" & ¬
			" const b=pickSend();" & ¬
			" if(!b)return 'NO_BUTTON';" & ¬
			" if(b.disabled||b.getAttribute('aria-disabled')==='true')return 'DISABLED';" & ¬
			" return 'READY';" & ¬
			"})()")
		
		if stateText is "READY" then
			set stableReady to stableReady + 1
			
			if stableReady is greater than or equal to 2 then
				return
			end if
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
		error "bridge_runner.py klarade inte självtestet (" & ¬
			errorNumber & "): " & errorMessage
	end try
	
	if testOutput does not contain "BRIDGE_RUNNER_SELF_TEST=OK" then
		error "Runnerns självtest gav oväntat svar: " & testOutput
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

on folderExists(folderPath)
	try
		set itemInfo to info for POSIX file folderPath
		return folder of itemInfo
	on error
		return false
	end try
end folderExists

on parentDirectory(filePath)
	set normalizedPath to my removeTrailingSlash(filePath)
	
	return do shell script ¬
		"/usr/bin/dirname " & quoted form of normalizedPath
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
		do script terminalCommand
	end tell
end openLogTerminal

on logStatus(auditRoot, messageText)
	set bridgeDirectory to auditRoot & "/.bridge"
	set controllerLogPath to bridgeDirectory & "/controller.log"
	
	set timestampText to do shell script ¬
		"/bin/date '+%Y-%m-%d %H:%M:%S'"
	
	set statusLine to timestampText & " | " & messageText
	
	do shell script ¬
		"/bin/mkdir -p " & quoted form of bridgeDirectory & ¬
		"; /usr/bin/printf '%s\\n' " & quoted form of statusLine & ¬
		" >> " & quoted form of controllerLogPath
end logStatus

-- MARK: - File and text helpers

on writeUTF8FileAtomic(filePath, fileContent)
	set temporaryPath to filePath & ¬
		".tmp-" & ((random number from 100000 to 999999) as text)
	
	my writeUTF8File(temporaryPath, fileContent)
	
	do shell script ¬
		"/bin/mv -f " & quoted form of temporaryPath & ¬
		" " & quoted form of filePath
end writeUTF8FileAtomic

on writeUTF8File(filePath, fileContent)
	set fileReference to ¬
		open for access POSIX file filePath with write permission
	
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
	
	repeat while valueText ends with "/" and ¬
		(length of valueText) > 1
		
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