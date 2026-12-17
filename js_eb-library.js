/* ==========================================================================
   EB lesson library behaviour — reserved for the By Schedule view.
   The schedule redesign (filters / expired detection / per-section
   pagination) was built 2026-09-07 and reverted to the original
   select_lesson design the same day at the user's request; the
   implementation lives in the plan's Progress log if it is ever wanted.
   No-op on pages without #ebScheduleCard. Loaded template-wide because
   index.shtml cannot conditionally load scripts.
   Busted via resource.xml key "eb-hash.js" — bump it on every edit.
   ========================================================================== */
(function () {
	'use strict';

	var scheduleCard = document.getElementById('ebScheduleCard');
	if (!scheduleCard) return;
})();
