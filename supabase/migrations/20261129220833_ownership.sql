/* Create what every owned table shares: the role its policies bind, the function that names the
	owner of a transaction, and the trigger function that keeps updated_at current. */

-- ------------------------------------------------------------------
-- Owner role
-- ------------------------------------------------------------------

-- Create the role the backend switches to for the length of one owner transaction
create role row_owner nologin;

-- Let the role that applies migrations, which the backend also signs in as, switch to row_owner
grant row_owner to current_user;

grant usage on schema public to row_owner;

-- ------------------------------------------------------------------
-- Shared functions
-- ------------------------------------------------------------------

-- Return the owner the current transaction acts for, or null when it names none
create function current_owner_id() returns uuid
language sql
stable
set search_path = ''
as $$
	select nullif(current_setting('app.owner_id', true), '')::uuid
$$;

-- Set updated_at to the time of the change whenever a row is updated
create function set_updated_at() returns trigger
language plpgsql
set search_path = ''
as $$
begin
	new.updated_at = now();
	return new;
end;
$$;
