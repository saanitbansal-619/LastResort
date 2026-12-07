-- How do individual guests compare to corporate organizations in advance booking time for sleeping rooms?
SELECT Customer.CustomerType, 
COUNT (Reservation.reservationID) AS totalBookings,
ROUND(AVG(julianday(ReservationPreferenceSleeping.checkInDate) - julianday(Reservation.dateResMade))) AS avgDaysInAdvance
FROM Reservation
JOIN Customer ON Reservation.customerID = Customer.customerID
JOIN ReservationPreference ON Reservation.reservationID = ReservationPreference.reservationID
JOIN ReservationPreferenceSleeping ON ReservationPreference.reservationPreferenceID = ReservationPreferenceSleeping.preferenceSID
GROUP BY Customer.customerType
ORDER BY avgDaysInAdvance DESC;
-- Ava 2. Pool and garage requests, with the number and percentage actually matched.
WITH Requested AS (
    SELECT lower(trim(p.proximityPref)) AS request, w.nearPool, w.nearGarage
    FROM ReservationPreferenceSleeping p
    JOIN RoomAssignment a ON a.reservationPreferenceID=p.preferenceSID
    JOIN Room r ON r.roomID=a.roomID JOIN Wings w ON w.wingID=r.wingID
    WHERE lower(trim(p.proximityPref)) IN ('near pool','near garage','near parking')
), Matches AS (
    SELECT CASE WHEN request='near pool' THEN 'Pool' ELSE 'Garage' END AS preference,
           CASE WHEN request='near pool' THEN nearPool ELSE nearGarage END AS matched
    FROM Requested
)
SELECT preference, COUNT(*) AS requestedRooms, SUM(matched) AS matchedRooms,
       ROUND(100.0*AVG(matched),1) AS matchPct
FROM Matches GROUP BY preference ORDER BY preference;

-- Ava 3. Repeat guests and the calendar nights across their completed stays.
SELECT g.guestID, g.guestFirstName, g.guestLastName, COUNT(*) AS totalStays,
       CAST(SUM(julianday(date(s.actualCheckOut))-julianday(date(s.actualCheckIn))) AS INTEGER) AS totalNightsStayed
FROM guest g JOIN Stay s ON s.guestID=g.guestID
WHERE s.actualCheckOut IS NOT NULL
GROUP BY g.guestID HAVING COUNT(*)>1
ORDER BY totalStays DESC, totalNightsStayed DESC, g.guestID;

-- Eric 1. Four-week occupancy by building, September 14–October 11 inclusive.
-- Gross inventory includes out-of-service rooms. Checkout day is not an occupied night.
WITH RECURSIVE Night(day) AS (
    VALUES ('2026-09-14')
    UNION ALL SELECT date(day, '+1 day') FROM Night WHERE day < '2026-10-11'
), Occupied AS (
    SELECT DISTINCT a.roomID, n.day
    FROM Stay s
    JOIN RoomAssignment a ON a.assignmentID = s.assignmentID
    JOIN Night n ON n.day >= date(s.actualCheckIn)
                AND (s.actualCheckOut IS NULL OR n.day < date(s.actualCheckOut))
)
SELECT h.hotelName, b.buildingName, COUNT(DISTINCT r.roomID) AS overnightRooms,
       COUNT(o.day) AS occupiedRoomNights, COUNT(*) AS grossRoomNights,
       ROUND(100.0 * COUNT(o.day) / COUNT(*), 1) AS grossOccupancyPct
FROM Building b
JOIN Hotel h ON h.hotelID = b.hotelID
JOIN Wings w ON w.buildingID = b.buildingID
JOIN Room r ON r.wingID = w.wingID AND r.sleepingCapacity > 0
CROSS JOIN Night n
LEFT JOIN Occupied o ON o.roomID = r.roomID AND o.day = n.day
GROUP BY h.hotelID, b.buildingID
ORDER BY grossOccupancyPct DESC, b.buildingName;

-- Eric 2. Available two-queen rooms for four, arriving November 11 and leaving November 15.
WITH Request(arrival, departure) AS (VALUES ('2026-11-11', '2026-11-15'))
SELECT h.hotelName, COUNT(*) AS qualifyingRooms, MIN(r.baseRate) AS lowestRate
FROM Hotel h
JOIN Building b ON b.hotelID = h.hotelID
JOIN Wings w ON w.buildingID = b.buildingID
JOIN Room r ON r.wingID = w.wingID
JOIN roomBed beds ON beds.roomID = r.roomID
CROSS JOIN Request
WHERE r.roomStatus = 'Available' AND r.sleepingCapacity >= 4
  AND beds.bedSize = 'Queen' AND beds.bedQuantity >= 2
  AND NOT EXISTS (
      SELECT 1 FROM RoomAssignment a
      JOIN ReservationPreferenceSleeping p ON p.preferenceSID = a.reservationPreferenceID
      WHERE a.roomID = r.roomID AND p.checkInDate < departure AND p.checkOutDate > arrival
  )
  AND NOT EXISTS (
      SELECT 1 FROM Stay s JOIN RoomAssignment a ON a.assignmentID = s.assignmentID
      WHERE a.roomID = r.roomID AND date(s.actualCheckIn) < departure
        AND (s.actualCheckOut IS NULL OR date(s.actualCheckOut) > arrival)
  )
  AND NOT EXISTS (
      SELECT 1 FROM EventRoomBooking eb WHERE eb.RoomID = r.roomID
        AND eb.BookingStatus = 'Confirmed' AND eb.BookingDate >= arrival AND eb.BookingDate < departure
  )
GROUP BY h.hotelID ORDER BY lowestRate;

-- Eric 3. Compare confirmed seats for the whole function in each time slot to forecast attendance.
WITH ConfirmedRooms AS (
    SELECT DISTINCT EventID, BookingDate, TimeSlotID, RoomID
    FROM EventRoomBooking WHERE BookingStatus = 'Confirmed'
)
SELECT e.EventName, c.BookingDate, t.SlotName, e.EstimatedAttendance,
       SUM(r.meetingCapacity) AS confirmedSeats,
       e.EstimatedAttendance - SUM(r.meetingCapacity) AS seatShortfall
FROM ConfirmedRooms c
JOIN Event e ON e.EventID = c.EventID
JOIN MeetingTimeSlot t ON t.TimeSlotID = c.TimeSlotID
JOIN Room r ON r.roomID = c.RoomID
GROUP BY e.EventID, c.BookingDate, t.TimeSlotID
HAVING SUM(r.meetingCapacity) < e.EstimatedAttendance
ORDER BY seatShortfall DESC;

-- Eric 4. Checkouts in the four-week reporting window, by property and combined.
-- Nights here belong to completed visits; occupancy in Eric 1 counts nights in the window.
WITH Completed AS (
    SELECT h.hotelName, julianday(date(s.actualCheckOut))-julianday(date(s.actualCheckIn)) AS nights
    FROM Stay s JOIN RoomAssignment a ON a.assignmentID=s.assignmentID
    JOIN Room r ON r.roomID=a.roomID JOIN Wings w ON w.wingID=r.wingID
    JOIN Building b ON b.buildingID=w.buildingID JOIN Hotel h ON h.hotelID=b.hotelID
    WHERE s.actualCheckOut >= '2026-09-14' AND s.actualCheckOut < '2026-10-12'
)
SELECT hotelName, COUNT(*) AS completedStays, CAST(SUM(nights) AS INTEGER) AS nightsStayed,
       ROUND(AVG(nights),2) AS averageNights FROM Completed GROUP BY hotelName
UNION ALL
SELECT 'Both properties', COUNT(*), CAST(SUM(nights) AS INTEGER), ROUND(AVG(nights),2) FROM Completed;

-- Roopak
-- Query 1: Total revenue for each service category
SELECT Service.category, COUNT(Charge.chargeID) AS numCharges, SUM(Charge.quantity * Charge.unitPrice) AS revenue
FROM Charge
JOIN Service ON Charge.serviceID = Service.serviceID
GROUP BY Service.category
ORDER BY revenue DESC;

-- Roopak 2. Remaining invoiced balance by account, including applicable tax.
-- Apply invoice-linked payments only. An unapplied account deposit is separate.
WITH InvoiceTotals AS (
    SELECT i.invoiceID, i.accountID,
           ROUND(SUM(c.quantity*c.unitPrice*a.splitPercent/100.0*(1+i.taxRate*s.isTaxable)),2) AS billed
    FROM Invoice i JOIN ChargeAllocation a ON a.invoiceID=i.invoiceID
    JOIN Charge c ON c.chargeID=a.chargeID JOIN Service s ON s.serviceID=c.serviceID
    WHERE i.status!='Paid' GROUP BY i.invoiceID
), Payments AS (
    SELECT invoiceID, SUM(amount) AS paid FROM Payment WHERE invoiceID IS NOT NULL GROUP BY invoiceID
)
SELECT b.accountID, b.accountType, g.guestFirstName, g.guestLastName,
       ROUND(SUM(MAX(0,it.billed-COALESCE(p.paid,0))),2) AS amountOwed
FROM InvoiceTotals it LEFT JOIN Payments p ON p.invoiceID=it.invoiceID
JOIN BillingAccount b ON b.accountID=it.accountID JOIN guest g ON g.guestID=b.guestID
GROUP BY b.accountID HAVING amountOwed>0 ORDER BY amountOwed DESC;

-- Roopak 3. Pre-tax charges allocated to each account type by service category.
SELECT Service.category, BillingAccount.accountType, SUM(Charge.quantity * Charge.unitPrice * ChargeAllocation.splitPercent / 100) AS amountAllocated
FROM ChargeAllocation
JOIN Charge ON ChargeAllocation.chargeID = Charge.chargeID
JOIN Service ON Charge.serviceID = Service.serviceID
JOIN BillingAccount ON ChargeAllocation.accountID = BillingAccount.accountID
GROUP BY Service.category, BillingAccount.accountType
ORDER BY Service.category, amountAllocated DESC;

-- Saanit 1. Four-week event roster; registered, checked-in and cancelled counts.
SELECT e.EventName, e.StartDateTime,
       COUNT(CASE WHEN a.AttendanceStatus = 'Registered' THEN 1 END) AS registered,
       COUNT(CASE WHEN a.AttendanceStatus = 'Checked In' THEN 1 END) AS checkedIn,
       COUNT(CASE WHEN a.AttendanceStatus = 'Cancelled' THEN 1 END) AS cancelled
FROM Event e
LEFT JOIN EventAttendance a ON a.EventID = e.EventID
WHERE e.StartDateTime >= '2026-09-14' AND e.StartDateTime < '2026-10-12'
GROUP BY e.EventID ORDER BY e.StartDateTime;

-- Saanit 2. Confirmed venue use, including time slots with no bookings.
SELECT t.SlotName, COUNT(b.BookingID) AS confirmedRoomBookings
FROM MeetingTimeSlot t LEFT JOIN EventRoomBooking b
  ON b.TimeSlotID = t.TimeSlotID AND b.BookingStatus = 'Confirmed'
 AND b.BookingDate >= '2026-09-14' AND b.BookingDate < '2026-10-12'
GROUP BY t.TimeSlotID ORDER BY confirmedRoomBookings DESC, t.StartTime;

-- Saanit 3. Forecast overnight guests by type of function in the same period.
SELECT EventType, COUNT(*) AS eventCount, SUM(EstimatedHotelGuests) AS expectedHotelGuests
FROM Event WHERE StartDateTime >= '2026-09-14' AND StartDateTime < '2026-10-12'
GROUP BY EventType ORDER BY expectedHotelGuests DESC, EventType;

-- Saanit 4. Internal front-desk work queue, oldest pending message first at each property.
SELECT h.hotelName, m.messageID, m.intendedRecipient, m.senderName, m.callbackContact,
       m.messageText, m.receivedAt,
       CASE WHEN m.matchedStayID IS NULL THEN 'Needs matching' ELSE 'Ready to deliver' END AS nextStep
FROM PendingGuestMessage m JOIN Hotel h ON h.hotelID = m.hotelID
ORDER BY h.hotelName, m.receivedAt, m.messageID;

-- Saanit 5. Directory-eligible guests as of a demo time (explicit opt-in only).
-- Front desk may accept a message by name even when the directory returns no row.
WITH Lookup(asOf) AS (VALUES ('2026-10-03 17:00:00'))
SELECT DISTINCT h.hotelName, g.guestFirstName, g.guestLastName
FROM Stay s JOIN StayPrivacy p ON p.stayID = s.stayID AND p.keepWhereaboutsPrivate = 0
JOIN guest g ON g.guestID = s.guestID
JOIN RoomAssignment a ON a.assignmentID = s.assignmentID
JOIN Room r ON r.roomID = a.roomID
JOIN Wings w ON w.wingID = r.wingID
JOIN Building b ON b.buildingID = w.buildingID
JOIN Hotel h ON h.hotelID = b.hotelID
CROSS JOIN Lookup
WHERE s.actualCheckIn <= asOf AND (s.actualCheckOut IS NULL OR s.actualCheckOut > asOf)
ORDER BY h.hotelName, g.guestLastName, g.guestFirstName;
