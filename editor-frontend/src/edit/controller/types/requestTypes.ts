import { type InFlightIdStatus, type Kind, ProvTypes } from "./idTypes";
import { type IdempotentCallable } from "./helperTypes";
import { Brand, type Effect } from "effect";
import type {
	CacheConflictException,
	ConnectionException,
	FatalException,
	NotFoundException,
} from "./errors";
import type { UnknownError } from "effect/Cause";
import type { Fiber } from "effect/Fiber";

/**
 * Type indicating what a request event is used for. Mainly used for logging and debugging.
 */
export type RequestVariant =
	| "addLabelGroup"
	| "addChapter"
	| "textOp"
	| "labelOp"
	| "addLabelData"
	| "reloadGroup"
	| "openChapter"
	| "closeChapter";

/**
 * Type representing a desired reservation of a state transition for a given id and kind.
 */
export type Reservation<K extends Kind> = {
	kind: K;
	id: ProvTypes[K];
	desiredState: InFlightIdStatus;
};

export type AnyReservation<T extends Kind> = T extends Kind ? Reservation<T> : never;

/**
 * Branded type for request keys, which are unique identifiers for requests that can be used to track and manage requests in the request manager. Branded for type safety and clarity. Should be generated using {@link generateRequestKey} to ensure uniqueness.
 */
export type RequestKey = string & Brand.Brand<"RequestKey">;
export const RequestKey = Brand.nominal<RequestKey>();

export const generateRequestKey = (): RequestKey => {
	const cryptoApi = globalThis.crypto;

	if (typeof cryptoApi?.randomUUID === "function") {
		return RequestKey(cryptoApi.randomUUID());
	}

	if (typeof cryptoApi?.getRandomValues === "function") {
		const bytes = new Uint8Array(16);
		cryptoApi.getRandomValues(bytes);
		bytes[6] = (bytes[6] & 0x0f) | 0x40;
		bytes[8] = (bytes[8] & 0x3f) | 0x80;
		const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0"));

		return RequestKey(
			[
				hex.slice(0, 4).join(""),
				hex.slice(4, 6).join(""),
				hex.slice(6, 8).join(""),
				hex.slice(8, 10).join(""),
				hex.slice(10, 16).join(""),
			].join("-"),
		);
	}

	throw new Error("UUID generation is unavailable in this browser.");
};

export type ReserveList = { [K in Kind]: Reservation<K>[] };

/**
 * Type representing a request to reserve.
 */
export type ReservationRequest = {
	/**
	 * List of reservations to make for this request. Branded as an IdempotentCallable to ensure that the reservation list is not re-evaluated multiple times, which could cause unintended side effects.
	 *
	 * Implementation note: when wait() returns false, all reservations in this list should be reserveable.
	 */
	reserveList: IdempotentCallable<ReserveList>;
	/**
	 * Skip this request if this function returns true provided that wait() returns false.
	 */
	skip: () => boolean;
	/**
	 * Returns true if the request should wait (dependencies not ready), false if it can proceed.
	 * NotFoundException indicates an invariant violation (ID not tracked) and is treated as fatal.
	 */
	wait: () => Effect.Effect<boolean, NotFoundException>;
};

/**
 * Base parameters for a request event.
 */
export type BaseRequestEvent = {
	/**
	 * Reservation request for this request event.  See {@link ReservationRequest} for details.
	 */
	reservationRequest: ReservationRequest;
	variant: RequestVariant;
	/**
	 * Handler that will be called if the request fails after all retries. Will call before corresponding reservation is released.
	 */
	onFailure: () => Effect.Effect<void>;
	/**
	 * Handler that will be called if the request encounters a fatal error. Will be called with the error that caused the fatal error, and before corresponding reservation is released.
	 */
	onFatalError: (err: Error) => Effect.Effect<void>;
	/**
	 * The number of times the request can be retried.
	 */
	retries: number;
	/**
	 * A request is passive (active = false) if it satisfies one of:
	 * - Does not modify backend state (e.g., fetching/reloading data).
	 * - Depends on the completion of another passive request.
	 *
	 * Active events (active = true) modify backend state and are dispatched with priority over passive events.
	 */
	active: boolean;
};

/**
 * Type representing a set of actions that can be performed to preprocess, send a request to the backend, and postprocess the response from the backend. Generic over the error type.
 */
type Sendable<E> = {
	/**
	 * Preprocess actions to perform before sending the request.
	 */
	preSend: () => Effect.Effect<void>;
	/**
	 * Send the request to the backend and return the response. Should throw an error if the request fails.
	 */
	send: (requestKey: RequestKey) => Effect.Effect<unknown, E>;
	/**
	 * Postprocess actions to perform after receiving the response from the backend. Will be called with the response data from the backend. Should throw a FatalException if postprocessing fails.
	 */
	postSend: (data: unknown) => Effect.Effect<void, FatalException>;
};

/**
 * Represents a request that is not cached on the backend.
 */
export type NoCachedRequestEvent = BaseRequestEvent &
	Sendable<ConnectionException | FatalException> & { cached: false };

/**
 * Represents a request that is cached on the backend.
 */
export type CachedRequestEvent = BaseRequestEvent &
	Sendable<ConnectionException | CacheConflictException | FatalException> & { cached: true };

export type RequestEvent = CachedRequestEvent | NoCachedRequestEvent;

export type NoCachedKeyedRequestEvent = NoCachedRequestEvent & { requestKey: RequestKey };
export type CachedKeyedRequestEvent = CachedRequestEvent & { requestKey: RequestKey };
/**
 * Keyed request event, which is a request event with a unique request key. Mainly used for tracking requests in the request manager.
 */
export type KeyedRequestEvent = NoCachedKeyedRequestEvent | CachedKeyedRequestEvent;

/**
 * Regenerates a unique request key for the given request.
 */
export const regenerateKey = <T extends BaseRequestEvent>(request: T) => {
	return { ...request, requestKey: generateRequestKey() };
};

/**
 * Consumes a retry attempt from the given request.
 */
export const consumeRetry = <T extends BaseRequestEvent>(request: T) => {
	return { ...request, retries: request.retries - 1 };
};

/**
 * Interface for a request manager. The request manager manages the queue of requests to be sent to the backend, and provides an interface for enqueuing requests, starting the request processing, and attaching triggers for request completion and errors. The request manager is responsible for ensuring the following invariants:
 * - If request A is enqueued before request B, there exists some resource R that both A and B depend on, and the corresponding reservations are incompatible, then A will be sent before B.
 * - For any request event, exactly one of the following functions will complete successfully: onFailure, onFatalError, or the postSend function if the request is successful.
 */
export type RequestManager = {
	/**
	 * Returns true if there are no unfinished requests.
	 */
	isQueueEmpty: () => boolean;
	/**
	 * Enqueue a single request event. Silently drops events if the request manager is shutting down.
	 */
	enqueueRequest: (request: RequestEvent) => void;

	/**
	 * Debounce the request queue.
	 */
	debounce: () => Effect.Effect<void>;
	/**
	 * Send requests until the queue is empty.
	 */
	start: () => Effect.Effect<Fiber<void, never>, UnknownError>;
	/**
	 * Lock and wait until all requests are finished. Effectively shuts down the request manager.
	 */
	waitFlush: () => Effect.Effect<void, UnknownError>; // await flush queue
	/**
	 * Forcefully stop the request manager. All pending requests will be dropped and no further requests will be processed. Use with caution, as this may leave the backend in an inconsistent state.
	 */
	forceStop: () => Effect.Effect<void, UnknownError>;
};
