CREATE UNIQUE INDEX staff_eligibility_one_pending_per_staff
    ON staff_eligibility_operations(staff_id) WHERE state = 'PENDING';
